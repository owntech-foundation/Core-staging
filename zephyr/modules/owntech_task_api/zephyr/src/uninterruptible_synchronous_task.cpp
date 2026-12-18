/*
 * Copyright (c) 2022-present LAAS-CNRS
 *
 *   This program is free software: you can redistribute it and/or modify
 *   it under the terms of the GNU Lesser General Public License as published by
 *   the Free Software Foundation, either version 2.1 of the License, or
 *   (at your option) any later version.
 *
 *   This program is distributed in the hope that it will be useful,
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *   GNU Lesser General Public License for more details.
 *
 *   You should have received a copy of the GNU Lesser General Public License
 *   along with this program.  If not, see <https://www.gnu.org/licenses/>.
 *
 * SPDX-License-Identifier: LGPL-2.1
 */

/*
 * @date   2024
 * @author Clément Foucher <clement.foucher@laas.fr>
 * @author Ayoub Farah Hassan <ayoub.farah-hassan@laas.fr>
 */


/* Current module */
#include "scheduling_common.h"

#ifdef CONFIG_OWNTECH_SAFETY_SUPERVISION
#include "safety_supervision.h"
#include "safety_trips.h"
#include "safety_selftest.h"
#endif

/* OwnTech Power API */
#include "timer.h"
#include "hrtim.h"
#include "SpinAPI.h"

#ifdef CONFIG_OWNTECH_SAFETY_API
#include "safety_internal.h"
#include "SafetyAPI.h"

/* Size of stack area used by error thread */
#define STACKSIZE 512
#define PRIORITY 0

void thread_error(void *, void *, void *);

K_THREAD_DEFINE(thread_error_id, STACKSIZE, thread_error, NULL, NULL, NULL,
				PRIORITY, 0, 0);

#endif

/**
 *  Local variables and constants
 */

/* Timer device */
static const struct device* timer6 = DEVICE_DT_GET(TIMER6_DEVICE);

/* Task status */
static task_status_t uninterruptibleTaskStatus = task_status_t::inexistent;

/* Interrupt source */
static scheduling_interrupt_source_t interrupt_source = source_uninitialized;

/* For HRTIM interrupts */
static task_function_t user_periodic_task = NULL;

/* Data dispatch */
static bool do_data_dispatch = false;
static uint32_t task_period = 0;     /* requested, in us: the contract (ADR 0019) */
static uint32_t task_period_ns = 0;  /* real period, in ns */

#ifdef CONFIG_OWNTECH_SAFETY_TEST_HOOKS
/* Safety L0 tests only: forbid the task's data dispatch (from now on, also
 * when the task starts later), to check that a sensor whose reading stops
 * or never comes latches a fault while the PWM runs (#23). */
static bool test_no_dispatch;
extern "C" void scheduling_test_data_dispatch(bool on)
{
	test_no_dispatch = !on;
}
#define TEST_NO_DISPATCH test_no_dispatch
#else
#define TEST_NO_DISPATCH false
#endif

/* Safety */
static bool safety_alert = false;

/* Private API */

#ifdef CONFIG_OWNTECH_SAFETY_API
void thread_error(void *, void *, void *)
{
	while (1)
	{
		if (safety_alert)
		{
			printk("SAFETY ERROR : reset the MCU \n");

			#ifdef CONFIG_SHIELD_TWIST
				printk(	"problem with I1 : %s \n"
						"problem with V1 : %s \n"
						"problem with I2 : %s \n"
						"problem with V2 : %s \n"
						"problem with Ihigh : %s \n"
						"problem with Vhigh : %s \n"
						, safety.getChannelError(I1_LOW) ? "true" : "false"
						, safety.getChannelError(V1_LOW) ? "true" : "false"
						, safety.getChannelError(I2_LOW) ? "true" : "false"
						, safety.getChannelError(V2_LOW) ? "true" : "false"
						, safety.getChannelError(I_HIGH) ? "true" : "false"
						, safety.getChannelError(V_HIGH) ? "true" : "false"
						);
			#endif

		}

		k_msleep(200);
	}
}
#endif

#ifdef CONFIG_OWNTECH_SAFETY_TIMING_PROBES
/* Timing tests only (issue #27): cycle counter between the blocks of the
 * control interrupt, accumulated into g_safety_timing. */
#include "safety_timing.h"
#define TB_MARK(i) (tb[(i)] = DWT->CYCCNT)
static void tb_record(const uint32_t *tb)
{
	volatile struct safety_timing *t = &g_safety_timing;
	if (t->reset) {
		for (int b = 0; b < SAFETY_TB_COUNT; b++) {
			t->max[b] = 0U;
			t->sum[b] = 0U;
		}
		t->periods = 0U;
		t->gate_lock_max = 0U;
		t->reset = 0U;
		return;
	}
	for (int b = 0; b < SAFETY_TB_COUNT; b++) {
		uint32_t d = tb[b + 1] - tb[b];
		if (d > t->max[b]) t->max[b] = d;
		t->sum[b] += d;
	}
	t->periods++;
}
#else
#define TB_MARK(i) ((void)0)
#endif

/* In hrtim.c (HRTIM driver, not public): a frequency change made while a
 * source_tim6 task runs waits for the task's next period (ADR 0019). */
extern "C" void hrtim_frequency_deferred_set(bool on);
extern "C" void hrtim_frequency_deferred_tick(void);

void user_task_proxy()
{
#ifdef CONFIG_OWNTECH_SAFETY_TIMING_PROBES
	uint32_t tb[SAFETY_TB_COUNT + 1];
#endif
	/* The task boundary: release a frequency change written since the last
	 * period (TIM6 only; on source_hrtim the master's repetition does it). */
	if (interrupt_source == source_tim6)
	{
		hrtim_frequency_deferred_tick();
	}
	TB_MARK(0);
#ifdef CONFIG_OWNTECH_SAFETY_API

	if (safety_task() != 0) safety_alert = true;

#endif
	TB_MARK(1);

	if (user_periodic_task != NULL)
	{
		if (do_data_dispatch == true && !TEST_NO_DISPATCH)
		{
			spin.data.doFullDispatch();
		}
		TB_MARK(2);

		user_periodic_task();
	}
	else
	{
		TB_MARK(2);
	}
	TB_MARK(3);

#ifdef CONFIG_OWNTECH_SAFETY_SUPERVISION
	/* Program-flow checkpoints (ADR 0009, #21): the application's task
	 * returned, the thresholds were read back, the sensors are plausible;
	 * only then is the watchdog fed. */
	safety_supervision_checkpoint(SAFETY_CP_USER_TASK);
	(void)safety_trips_check();
	safety_supervision_checkpoint(SAFETY_CP_TRIPS_CHECKED);
	TB_MARK(4);
	safety_plausibility_period();
	TB_MARK(5);
	safety_supervision_feed();
	TB_MARK(6);
#ifdef CONFIG_OWNTECH_SAFETY_TIMING_PROBES
	tb_record(tb);
#endif
#endif
}

/* Public API */

void scheduling_set_uninterruptible_synchronous_task_interrupt_source(
									scheduling_interrupt_source_t int_source)
{
	interrupt_source = int_source;
}

/* Longest periods each interrupt source can produce (Core#174). */
static const uint32_t TIM6_MAX_PERIOD_US   = 6553;
static const uint32_t HRTIM_MAX_REPETITION = 256;

/* Largest distance between the requested and the real task period, in % (ADR 0019) */
static const uint32_t TASK_PERIOD_TOLERANCE_PERCENT = 5;

/**
 * Whole number of master periods nearest to a task period, counted in clock
 * counts, not in rounded us (Core-staging#175). @return HRTIM_FREQUENCY_OK and
 * the repetition and real period, or HRTIM_FREQUENCY_TASK_REPETITION or
 * HRTIM_FREQUENCY_TASK_TOLERANCE.
 */
static int8_t task_repetition(uint32_t master_period, uint32_t period_us,
                              uint32_t *repetition, uint32_t *real_ns)
{
	uint64_t clock = hrtim_master_clock_hz();
	uint64_t task_counts = ((uint64_t)period_us * clock + 500000U) / 1000000U;
	uint64_t n = (task_counts + master_period / 2U) / master_period;
	if (n == 0U)
	{
		n = 1U;
	}
	uint64_t real_counts = n * master_period;
	*repetition = (uint32_t)n;
	*real_ns = (uint32_t)((real_counts * 1000000000ULL + clock / 2U) / clock);

	if (n > HRTIM_MAX_REPETITION)
		return HRTIM_FREQUENCY_TASK_REPETITION;

	uint64_t error = (real_counts > task_counts) ? (real_counts - task_counts)
	                                             : (task_counts - real_counts);
	if (error * 100U > task_counts * TASK_PERIOD_TOLERANCE_PERCENT)
		return HRTIM_FREQUENCY_TASK_TOLERANCE;

	return HRTIM_FREQUENCY_OK;
}

static void task_refusal_message(const char *call, int8_t rc, uint32_t n, uint32_t real_ns)
{
	/* No message from an interrupt (the critical task makes no kernel call, ADR 0010): the code says it. */
	if (k_is_in_isr())
		return;
	if (rc == HRTIM_FREQUENCY_TASK_REPETITION)
	{
		printk("%s: the critical task's %u us would be %u PWM periods; source_hrtim "
		       "reaches at most %u: use a shorter period or source_tim6\n", call,
		       (unsigned)task_period, (unsigned)n, (unsigned)HRTIM_MAX_REPETITION);
	}
	else if (rc == HRTIM_FREQUENCY_TASK_TOLERANCE)
	{
		printk("%s: the nearest whole number of PWM periods (%u) gives %u.%03u us "
		       "for the critical task's %u us, more than %u %% off\n", call, (unsigned)n,
		       (unsigned)(real_ns / 1000U), (unsigned)(real_ns % 1000U),
		       (unsigned)task_period, (unsigned)TASK_PERIOD_TOLERANCE_PERCENT);
	}
}

/* In data_dispatch.cpp (spin API, not public). */
bool data_dispatch_fits(uint32_t pwm_periods);

/* One task period's samples must fit the dispatch buffer sized at
 * startCritical() (ADR 0019): the same rule as the start's warning. */
static int8_t dispatch_check(uint32_t pwm_periods)
{
	if ( (do_data_dispatch == false) || data_dispatch_fits(pwm_periods) )
		return HRTIM_FREQUENCY_OK;
	if (!k_is_in_isr())
	{
		printk("setFrequency: %u PWM periods per task period: their samples would not fit "
		       "the data buffer sized at startCritical(); start the critical task at the "
		       "highest frequency you will use\n", (unsigned)pwm_periods);
	}
	return HRTIM_FREQUENCY_DISPATCH_BUFFER;
}

/* Called by hrtim_change_frequency() while a critical task is defined on
 * source_hrtim: the task keeps its period, or the change is refused (ADR 0019). */
static int8_t task_frequency_check(uint32_t new_master_period, uint32_t *repetition)
{
	uint32_t n, real_ns;
	int8_t rc = task_repetition(new_master_period, task_period, &n, &real_ns);
	if (rc != HRTIM_FREQUENCY_OK)
	{
		task_refusal_message("setFrequency", rc, n, real_ns);
		return rc;
	}
	rc = dispatch_check(n);
	if (rc != HRTIM_FREQUENCY_OK)
		return rc;
	*repetition = n;
	task_period_ns = real_ns;
	return HRTIM_FREQUENCY_OK;
}

/* Same with source_tim6: the period does not move, only the conversions per
 * run (one more or less when the period is not a whole number of PWM periods). */
static int8_t task_frequency_check_tim6(uint32_t new_master_period, uint32_t *repetition)
{
	*repetition = 0U;
	if (new_master_period == 0U)
		return HRTIM_FREQUENCY_OK;
	uint64_t clock = hrtim_master_clock_hz();
	uint64_t task_counts = (uint64_t)task_period * clock / 1000000U;
	uint32_t n = (uint32_t)((task_counts + new_master_period / 2U) / new_master_period);
	return dispatch_check(n);
}

/* PWM periods in one task period, to the nearest (TIM6 dispatch). */
static uint32_t pwm_periods_per_task()
{
	uint32_t master_period = hrtim_period_Master_get();
	if (master_period == 0U)
		return 0U;
	uint64_t clock = hrtim_master_clock_hz();
	uint64_t task_counts = (uint64_t)task_period * clock / 1000000U;
	return (uint32_t)((task_counts + master_period / 2U) / master_period);
}

float scheduling_get_uninterruptible_synchronous_task_period_us()
{
	return (float)task_period_ns / 1000.0f;
}

int8_t scheduling_define_uninterruptible_synchronous_task(
									task_function_t periodic_task,
									uint32_t task_period_us)
{
	if ( (uninterruptibleTaskStatus != task_status_t::inexistent) &&
		 (uninterruptibleTaskStatus != task_status_t::suspended))
		return -1;

	if (periodic_task == NULL)
		return -1;

	if (interrupt_source == source_tim6)
	{
		if (device_is_ready(timer6) == false)
			return -1;

		/* TIM6 counts at 10 MHz with a 16-bit auto-reload (period * 10 - 1),
		 * so it cannot produce a period above 6553 us. */
		if ( (task_period_us == 0) ||
			 (task_period_us > TIM6_MAX_PERIOD_US) )
		{
			printk("Critical task: %u us is out of source_tim6's range "
				   "(1 to %u us)\n", (unsigned)task_period_us,
				   (unsigned)TIM6_MAX_PERIOD_US);
			return -1;
		}

		task_period = task_period_us;
		task_period_ns = task_period_us * 1000U;
		user_periodic_task = periodic_task;
		/* TIM6 keeps its own period: a PWM change only checks the dispatch buffer. */
		hrtim_frequency_hook_set(task_frequency_check_tim6);

		/* Everything OK, go on with timer configuration */
		struct timer_config_t timer_cfg = {0};
		timer_cfg.timer_enable_irq       = 1;
		timer_cfg.timer_irq_callback     = user_task_proxy;
		timer_cfg.timer_irq_t_usec       = task_period_us;
		timer_cfg.timer_use_zero_latency = 1;

		timer_config(timer6, &timer_cfg);

		uninterruptibleTaskStatus = task_status_t::defined;

		return 0;
	}
	else if (interrupt_source == source_hrtim)
	{
		uint32_t master_period = hrtim_period_Master_get();

		if ( (master_period == 0) || (task_period_us == 0) )
			return -1;

		/* The nearest whole number of PWM periods, in clock counts
		 * (Core-staging#175, ADR 0019). */
		uint32_t repetition, real_ns;
		uint32_t previous = task_period;
		task_period = task_period_us;  /* for the message */
		int8_t rc = task_repetition(master_period, task_period_us,
		                            &repetition, &real_ns);
		if (rc != HRTIM_FREQUENCY_OK)
		{
			task_refusal_message("Critical task", rc, repetition, real_ns);
			task_period = previous;
			return -1;
		}

		task_period_ns = real_ns;
		user_periodic_task = periodic_task;
		hrtim_PeriodicEvent_configure(MSTR, repetition, user_task_proxy);
		hrtim_frequency_hook_set(task_frequency_check);

		uninterruptibleTaskStatus = task_status_t::defined;

		return 0;
	}

	return -1;
}

void scheduling_start_uninterruptible_synchronous_task(
									bool manage_data_acquisition)
{
	if ( (uninterruptibleTaskStatus != task_status_t::defined) &&
		 (uninterruptibleTaskStatus != task_status_t::suspended) )
		return;

	if (interrupt_source == scheduling_interrupt_source_t::source_uninitialized)
		return;

	if (spin.data.startedUnattended() == true)
	{
		/**
		 * The Safety API started acquisition for its ADC watchdogs (the
		 * first PWM output came first): DMA only, externally triggered,
		 * and nobody dispatches. The task takes the dispatch over whatever
		 * manage_data_acquisition says, or every reading stays "no value"
		 * and the sensor plausibility checks see nothing (ADR 0009).
		 * Its DMA buffers were sized for UNATTENDED_DMA_DEPTH samples: a
		 * task period whose samples do not fit makes the readings stale
		 * (the frozen-sensor check then trips). Same rule as setFrequency().
		 */
		do_data_dispatch = true;
		uint32_t per_dispatch = (interrupt_source == scheduling_interrupt_source_t::source_hrtim)
		                        ? hrtim_PeriodicEvent_GetRep(MSTR)
		                        : pwm_periods_per_task();
		if (data_dispatch_fits(per_dispatch) == false)
		{
			printk("data: %u PWM periods per task period, more samples than the %u the Safety "
			       "API's acquisition buffers hold: start data acquisition before the first "
			       "PWM output\n",
			       (unsigned)per_dispatch, (unsigned)DataAPI::UNATTENDED_DMA_DEPTH);
		}
	}
	else if ( (manage_data_acquisition == true) && (spin.data.started() == false) )
	{
		/**
		 * If Data Acquisition has not been started yet,
		 * then Scheduling will be in charge of data dispatch
		 */
		do_data_dispatch = true;

		/* Configure Data Acquisition module */
		spin.data.setDispatchMethod(DispatchMethod_t::externally_triggered);

		uint32_t repetition;
		if (interrupt_source == scheduling_interrupt_source_t::source_hrtim)
		{
			repetition = hrtim_PeriodicEvent_GetRep(MSTR);
		}
		else /* (interrupt_source == scheduling_interrupt_source_t::source_tim6) */
		{
			repetition = pwm_periods_per_task();
			if (repetition == 0)
			{
				return;
			}
		}
		spin.data.setRepetitionsBetweenDispatches(repetition);

		/* Then start it */
		spin.data.start();
	}

#ifdef CONFIG_OWNTECH_SAFETY_SUPERVISION
	/**
	 * Arm the Safety API here, in the calling thread, before the task's
	 * interrupt runs: most applications enable their first PWM output in
	 * the critical task, and arming prints and reads NVS (ADR 0017). If it
	 * fails, the task still starts and every output enable is refused.
	 */
	(void)safety_supervision_arm_before_critical_task();
	if ( (spin.data.startedUnattended() == true) && (do_data_dispatch == false) )
	{
		/* Arming started acquisition for its ADC watchdogs: the task dispatches it (see above). */
		do_data_dispatch = true;
	}
#endif

	if (interrupt_source == source_tim6)
	{
		if (device_is_ready(timer6) == false)
			return;

		hrtim_frequency_deferred_set(true);
		timer_start(timer6);

		uninterruptibleTaskStatus = task_status_t::running;
#ifdef CONFIG_OWNTECH_SAFETY_SUPERVISION
		safety_supervision_feeder_attach(task_period);
#endif
	}
	else if (interrupt_source == source_hrtim)
	{
		if (user_periodic_task == NULL)
			return;

		hrtim_PeriodicEvent_en(MSTR);

		uninterruptibleTaskStatus = task_status_t::running;
#ifdef CONFIG_OWNTECH_SAFETY_SUPERVISION
		safety_supervision_feeder_attach(task_period);
#endif
	}
}

void scheduling_stop_uninterruptible_synchronous_task()
{
	if (uninterruptibleTaskStatus != task_status_t::running)
		return;

	if (interrupt_source == source_tim6)
	{
		if (device_is_ready(timer6) == false)
			return;

		timer_stop(timer6);
		hrtim_frequency_deferred_set(false);

		uninterruptibleTaskStatus = task_status_t::suspended;
#ifdef CONFIG_OWNTECH_SAFETY_SUPERVISION
		safety_supervision_feeder_detach();
#endif
	}
	else if (interrupt_source == source_hrtim)
	{
		hrtim_PeriodicEvent_dis(MSTR);

		uninterruptibleTaskStatus = task_status_t::suspended;
#ifdef CONFIG_OWNTECH_SAFETY_SUPERVISION
		safety_supervision_feeder_detach();
#endif
	}
}
