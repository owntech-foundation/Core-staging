/*
 * Copyright (c) 2020-present LAAS-CNRS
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
 * @file
 * @brief   PWM management layer by inverter leg
 * @date    2023
 * @author  Hugues Larrive <hugues.larrive@laas.fr>
 * @author  Antoine Boche <antoine.boche@laas.fr>
 * @author  Luiz Villa <luiz.villa@laas.fr>
 * @author  Clément Foucher <clement.foucher@laas.fr>
 * @author  Ayoub Farah Hassan <ayoub.farah-hassan@laas.fr>
 */

/* include */
#include <stm32_ll_rcc.h>
#include <zephyr/irq.h>
#include "assert.h"
#include "hrtim.h"


/** @brief Defines the HRTIM IRQ Number */
static const uint8_t HRTIM_IRQ_NUMBER = 67;
/** @brief Defines the HRTIM IRQ Priority (Maximum) */
static const uint8_t HRTIM_IRQ_PRIO = 0;
/** @brief Defines the HRTIM IRQ Flag */
static const uint8_t HRTIM_IRQ_FLAGS = 0;
/** @brief Defines the HRTIM Clock Resolution in pico seconds */
static float32_t HRTIM_CLK_RESOLUTION = 184e-6;
/** @brief Defines the HRTIM Clock Minimum Defaulf Frenquency to 200kHz */
static uint32_t HRTIM_MINIM_FREQUENCY = TU_DEFAULT_FREQ;

/** @brief User callback for ISR */
static hrtim_callback_t user_callback = NULL;

/** @brief User callbacks for the period event of TIMA..TIMF (MSTR uses user_callback) */
static hrtim_callback_t tu_callback[HRTIM_STU_NUMOF] = {NULL};

/* Default values to initialize all the timer */

/** @brief Listing all timing units, TIMA to TIMF */
static hrtim_tu_t list_tu[HRTIM_STU_NUMOF] =
    {TIMA, TIMB, TIMC, TIMD, TIME, TIMF};

/** @brief Sets the default phase shifts for all timing unist. 
 * 
 * All timing units phase shift are referenced to the master,
   with the exception of TIMF */
static hrtim_tu_t phase_shift_compare_units[HRTIM_STU_NUMOF] =
    {MSTR, MSTR, MSTR, MSTR, MSTR, TIMA};

/** @brief Sets default phase shift trigger source */
static hrtim_reset_trig_t phase_shift_reset_trig[HRTIM_STU_NUMOF] =
    {MSTR_PER, PWMA_CMP2, MSTR_CMP2, MSTR_CMP3, MSTR_CMP4, MSTR_CMP1};

/** @brief Sets the default PWM output high side */
static hrtim_output_units_t tu_output_high[HRTIM_STU_NUMOF] =
    {PWMA1, PWMB1, PWMC1, PWMD1, PWME1, PWMF1};

/** @brief Sets the default PWM output low side */
static hrtim_output_units_t tu_output_low[HRTIM_STU_NUMOF] =
    {PWMA2, PWMB2, PWMC2, PWMD2, PWME2, PWMF2};

/** @brief Sets the GPIO structure to which the TU pins belong */
static GPIO_TypeDef *unit[HRTIM_STU_NUMOF] =
    {GPIOA, GPIOA, GPIOB, GPIOB, GPIOC, GPIOC};

/** @brief Associates the gpio clock of each timing unit */
static hrtim_gpio_clock_number_t clk_gpio[HRTIM_STU_NUMOF] =
    {CLK_GPIOA, CLK_GPIOA, CLK_GPIOB, CLK_GPIOB, CLK_GPIOC, CLK_GPIOC};

/** @brief Sets the gpio pin of the high side */
static uint32_t switch_H_pin[HRTIM_STU_NUMOF] =
    {LL_GPIO_PIN_8, LL_GPIO_PIN_10, LL_GPIO_PIN_12,
     LL_GPIO_PIN_14, LL_GPIO_PIN_8, LL_GPIO_PIN_6};

/** @brief Sets the gpio pin of the low side */
static uint32_t switch_L_pin[HRTIM_STU_NUMOF] =
    {LL_GPIO_PIN_9, LL_GPIO_PIN_11, LL_GPIO_PIN_13,
     LL_GPIO_PIN_15, LL_GPIO_PIN_9, LL_GPIO_PIN_7};

/** @brief Sets the default alternate functions for each PWM pin*/
static uint32_t alternate_function[HRTIM_STU_NUMOF] =
    {LL_GPIO_AF_13, LL_GPIO_AF_13, LL_GPIO_AF_13,
     LL_GPIO_AF_13, LL_GPIO_AF_3, LL_GPIO_AF_13};

/** @brief Sets the ADC trigger update source for each PWM unit */
static hrtim_adc_trigger_t tu_adc_trigger[HRTIM_STU_NUMOF] =
    {ADCTRIG_3, ADCTRIG_2, ADCTRIG_1, ADCTRIG_2, ADCTRIG_2, ADCTRIG_2};

/** @brief Sets the ADC event related to the ADC for each timing unit*/
static hrtim_adc_event_t tu_adc_events[HRTIM_STU_NUMOF] =
    {PWMA_UPDT, PWMB_UPDT, PWMC_UPDT, PWMD_UPDT, PWME_UPDT, PWMF_UPDT};

/** @brief Sets the ADC trigger source linked to each timing unit */
static hrtim_adc_source_t tu_adc_source[HRTIM_STU_NUMOF] =
    {TIMA_CMP3, TIMB_CMP3, TIMC_CMP3, TIMD_CMP3, TIME_CMP3, TIMF_CMP3};

/** @brief Sets the external event trigger for each timing unit*/
static hrtim_external_trigger_t tu_external_trig[HRTIM_STU_NUMOF] =
    {EEV4, EEV1, EEV5, EEV1, EEV1, EEV1};


/** @brief Sets a variable to hold the switch convention high-side (BUCK) */
static hrtim_switch_convention_t conv_PWMx1 = PWMx1;
/** @brief Sets a variable to hold the switch convention low-side (BOOST) */
static hrtim_switch_convention_t conv_PWMx2 = PWMx2;

/** @brief Master timer unit structure */
timer_hrtim_t timerMaster = {
    .pwm_conf.frequency = TU_DEFAULT_FREQ,
    .pwm_conf.unit_on = UNIT_OFF,

    .comp_usage.cmp1 = FREE,
    .comp_usage.cmp1_value = 0,
    .comp_usage.cmp2 = FREE,
    .comp_usage.cmp2_value = 0,
    .comp_usage.cmp3 = FREE,
    .comp_usage.cmp3_value = 0,
    .comp_usage.cmp4 = FREE,
    .comp_usage.cmp4_value = 0,

    .phase_shift.compare_tu = MSTR,
    .phase_shift.reset_trig = MSTR_PER,
};

/** @brief timer unit A structure */
timer_hrtim_t timerA;
/** @brief timer unit B structure */
timer_hrtim_t timerB;
/** @brief timer unit C structure */
timer_hrtim_t timerC;
/** @brief timer unit D structure */
timer_hrtim_t timerD;
/** @brief timer unit E structure */
timer_hrtim_t timerE;
/** @brief timer unit F structure */
timer_hrtim_t timerF;

/** @brief Aggregates all timing units into a single structure */
timer_hrtim_t *tu_channel[HRTIM_STU_NUMOF] =
    {&timerA, &timerB, &timerC, &timerD, &timerE, &timerF};

/* Private functions */

/**
 * @brief PRIVATE FUNCTION - Initialize the HRTIM clock and calibration logic.
 *
 * This function performs the low-level clock setup for the High-Resolution 
 * Timer (HRTIM) peripheral. It must be called before any HRTIM configuration 
 * is applied.
 *
 * - Enables the appropriate PLL output as the clock source (on STM32F3 only).
 *
 * - Enables the APB2 clock for the HRTIM peripheral.
 *
 * - Issues a Data Synchronization Barrier (`__DSB`) to ensure all memory 
 *   operations complete.
 *
 * - Configures the HRTIM DLL (Delay Locked Loop) for continuous calibration 
 *   with a 14μs period.
 *
 * - Waits for the calibration to complete before returning.
 *
 */
static inline void _clk_init()
{
#if defined(CPU_FAM_STM32F3) || defined(CONFIG_SOC_SERIES_STM32F3X)
    /* 1. selection of the high-speed PLL output */
    RCC->CFGR3 |= hrtim_config[hrtim].rcc_sw_mask;
#endif
    /* 2. clock enable for the registers mapped on the APB2 bus */
    LL_APB2_GRP1_EnableClock(LL_APB2_GRP1_PERIPH_HRTIM1);

    __DSB(); /* from cmsis_armcc.h */
    /* Data Synchronization Barrier
     * Acts as a special kind of Data Memory Barrier.
     * It completes when all explicit memory accesses before this
     * instruction complete. */

    /* HRTIM DLL initialization */
    /* DLL calibration: periodic calibration enabled, period set to 14μs */
    LL_HRTIM_ConfigDLLCalibration(HRTIM1,
                                  LL_HRTIM_DLLCALIBRATION_MODE_CONTINUOUS,
                                  LL_HRTIM_DLLCALIBRATION_RATE_3);

    /* Check DLL end of calibration flag */
    while (LL_HRTIM_IsActiveFlag_DLLRDY(HRTIM1) == RESET)
    {
        /* Wait */
    }
}

/**
 * @brief PRIVATE FUNCTION - Return the position of the most significant set 
 *        bit in an unsigned integer.
 *
 * This function computes the index (zero-based) of the most significant bit 
 * (MSB) set to 1 in the given unsigned integer.
 *
 * - Uses the `__builtin_clz` GCC intrinsic to count leading zeros.
 *
 * - Returns `(8 * sizeof(v)) - __builtin_clz(v) - 1`, which corresponds to 
 *   the MSB position.
 *
 * @param v The input unsigned integer.
 *
 * @return The zero-based index of the highest set bit.
 *         Behavior is undefined if `v == 0`.
 *
 */
static inline unsigned _msb(unsigned v)
{
    /* Return the most significant bit */
    return 8 * sizeof(v) - __builtin_clz(v) - 1;
}

/**
 * @brief PRIVATE FUNCTION - Compute the HRTIM period and prescaler 
 *        configuration from a target frequency.
 *
 * This function calculates the required timer period and prescaler value to 
 * match a target frequency using the high-resolution timer (HRTIM). It updates 
 * the given timer unit's configuration structure and returns the actual 
 * achievable frequency.
 *
 * - Computes `f_hrtim` from the `APB2` clock (adjusted per STM32 family).
 *
 * - Calculates the ideal period in HRTIM resolution units with preserved 
 *   accuracy.
 *
 * - Determines the maximum allowed period based on the HRTIM minimum frequency.
 *
 * - Computes the necessary prescaler (`ckpsc`) using the most significant 
 *   bit of the period.
 *
 * - Synchronizes the prescaler with the master timer to ensure aligned PWM 
 *   timing units.
 *
 * - Divides the period by the prescaler to get the effective period for the 
 *   timer.
 *
 * - Ensures the period falls within the minimum and maximum hardware-supported 
 *   range.
 *
 * - Adjusts prescaler and period if required to meet constraints.
 *
 * - Stores the final computed period into `tu->pwm_conf.period`.
 *
 * @param freq Desired output frequency in Hz.
 * @param tu Pointer to the timer unit configuration structure to update.
 * @param freq_mult 2 when the unit counts up-down (freq is then twice the
 *        PWM frequency), else 1. Used for the frequency limits only.
 *
 * @return The actual frequency achieved after applying prescaler and rounding.
 *
 */
static inline uint32_t _period_ckpsc(uint32_t freq, timer_hrtim_t *tu,
                                     uint32_t freq_mult)
{
#if defined(CONFIG_SOC_SERIES_STM32F3X)
    uint32_t f_hrtim = hrtim_get_apb2_clock() * 2;
#elif defined(CONFIG_SOC_SERIES_STM32G4X)
    uint32_t f_hrtim = hrtim_get_apb2_clock();
#else
#warning "unsupported stm32XX family"
#endif

    /* t_hrck = f_hrck / freq but f_hrck = (f_hrtim * 32) which is too
     * big for an uint32 so we will firstly divide f_hrtim then also add
     * the modulo to preserve accuracy. */
    uint32_t period = (f_hrtim / freq) * 32 + (f_hrtim % freq) * 32 / freq;

    /* The period_max is the desired maximum period (or minimum frequency)
       to reach */
    uint32_t period_max =
        (f_hrtim / HRTIM_MINIM_FREQUENCY) * 32
        + (f_hrtim % HRTIM_MINIM_FREQUENCY) * 32 / HRTIM_MINIM_FREQUENCY;

    /* period = t_hrck / 2^ckpsc so bits over 15 position directly give
     * the needed prescaller */
    tu->pwm_conf.ckpsc = (_msb(period_max) > 15) ? _msb(period_max) - 15 : 0;

    /* All the timing unit receive the master timer prescaler to
       to make sure that they have the same to be synchronized. */
    tu->pwm_conf.ckpsc = timerMaster.pwm_conf.ckpsc;
    period /= (1 << tu->pwm_conf.ckpsc);

    /* From the f334 reference manual :
     * - The period and compare values must be within a lower and an upper
     * limit related to the high-resolution implementation and listed in
     * 
     * Table 82:
     *   - The minimum value must be greater than or equal to 3 periods of
     * the f HRTIM clock
     *   - The maximum value must be less than or equal to 0xFFFF - 1
     * periods of the f HRTIM clock */
    uint16_t min_period = tu->pwm_conf.ckpsc < 5 ?
        (96 >> tu->pwm_conf.ckpsc) : 0x3;

    uint16_t max_period = tu->pwm_conf.ckpsc < 4 ?
        (0xffff - (32 >> tu->pwm_conf.ckpsc)) : 0xfffd;

    /* Adjust prescaler and period if needed */
    if (period > (uint32_t)max_period)
    {
        tu->pwm_conf.ckpsc = tu->pwm_conf.ckpsc + 1;
        period /= 2;
    }
    /* Verify parameters */
    assert((tu->pwm_conf.ckpsc <= 7) &&
            (period >= min_period)   &&
            (period <= max_period));

    /* Note: with period = max_period (48MHz frequency for f344) it
     * theorically not possible to obtain PWM because this limitation
     * also concern compare value, but it is probably possible to
     * workaround this limitation and manage a duty cycle using the
     * dead-time generator which have a 868ps resolution... */

    tu->pwm_conf.period = (uint16_t)period;

    /* Stores the maximum and minimum duty cycle for the timing unit */
    tu->pwm_conf.duty_max = HRTIM_MAX_PER_and_CMP_REG_VALUES[tu->pwm_conf.ckpsc];
    tu->pwm_conf.duty_min = HRTIM_MIN_PER_and_CMP_REG_VALUES[tu->pwm_conf.ckpsc];

    /* Limits of the unit at this prescaler (read by the PwmHAL getters).
     * The counter runs at f_hrck = f_hrtim * 32 / 2^ckpsc. */
    uint64_t f_hrck = ((uint64_t)f_hrtim * 32U) >> tu->pwm_conf.ckpsc;
    tu->pwm_conf.resolution =
        (uint32_t)((1000000000000ULL + f_hrck / 2U) / f_hrck);
    tu->pwm_conf.max_period = HRTIM_MAX_PER_and_CMP_REG_VALUES[tu->pwm_conf.ckpsc];
    tu->pwm_conf.min_period = HRTIM_MIN_PER_and_CMP_REG_VALUES[tu->pwm_conf.ckpsc];
    /* Up-down counting halves the PWM frequency for a given counter period */
    uint32_t div = freq_mult * (uint32_t)tu->pwm_conf.max_period;
    tu->pwm_conf.max_frequency =
        (uint32_t)(f_hrck / (freq_mult * (uint64_t)tu->pwm_conf.min_period));
    uint32_t hw_min_frequency = (uint32_t)((f_hrck + div - 1U) / div);
    /* Keep the minimum given at initialisation if it is higher */
    if (tu->pwm_conf.min_frequency < hw_min_frequency)
    {
        tu->pwm_conf.min_frequency = hw_min_frequency;
    }

    /* Stores the maximum and minimum duty cycle for the user */
    tu->pwm_conf.duty_max_user = tu->pwm_conf.period * 0.9;
    tu->pwm_conf.duty_min_user = tu->pwm_conf.period * 0.1;
    tu->pwm_conf.duty_max_user_float = 0.9;
    tu->pwm_conf.duty_min_user_float = 0.1;


    /* Compute and return the effective frequency */
    uint32_t frequency =
        ((f_hrtim / period) * 32
        + (f_hrtim % period) * 32 / period) / (1 << tu->pwm_conf.ckpsc);    
    return frequency;
}

/**
 * @brief Busy-waits `us` microseconds on the DWT cycle counter, and turns the
 *        counter on if it is off.
 *
 * `_hrtim_callback()` runs in a zero-latency interrupt: it must make no kernel
 * call. `k_busy_wait()` takes the SysTick driver's spinlock, so from this
 * interrupt it can preempt a holder of that lock and reboot the board
 * (CONFIG_SPIN_VALIDATE assert, L0-ADD-02.b, ADR 0010).
 */
static inline void hrtim_cycle_wait_us(uint32_t us)
{
    if ((DWT->CTRL & DWT_CTRL_CYCCNTENA_Msk) == 0U)
    {
        CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
        DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    }
    uint32_t start = DWT->CYCCNT;
    uint32_t span = us * (SystemCoreClock / 1000000U);
    while ((DWT->CYCCNT - start) < span)
    {
    }
}

/**
 * @brief PRIVATE FUNCTION - Handle HRTIM synchronization events and user 
 *        callback triggering.
 *
 * This function manages various HRTIM (High-Resolution Timer) synchronization 
 * conditions and clears the corresponding hardware flags. It also temporarily 
 * switches a GPIO pin mode to generate a synchronization pulse if required, 
 * and finally calls a user-defined callback if one is set.
 *
 * - Clears the master repetition flag if no synchronization input is configured.
 *
 * - Clears the synchronization flag if an external synchronization event is 
 *   detected.
 *
 * - If synchronization output is configured as a positive pulse:
 *
 *   - Temporarily switches `PB1` to alternate function mode to emit a pulse.
 *
 *   - Waits briefly (1μs) to complete the pulse.
 *
 *   - Restores `PB1` to output mode.
 *
 * - Executes the user-defined callback if it is not `NULL`.
 *
 */
/* A frequency change waiting for the master's next update (ADR 0019): the
 * timing units take their update from the master's until it is done. */
static volatile bool frequency_switch_pending = false;
static uint32_t unit_update_trig[PWMF + 1];

/* With a critical task on TIM6 (not synchronised with the HRTIM), a frequency
 * change waits for the task's next period (ADR 0019): the new values are
 * written with the updates suspended, the TIM6 interrupt releases them, and
 * every unit, on the master's update, switches at the first master period
 * that follows. NONE: nothing waits. WRITTEN: written, updates suspended.
 * RELEASED: updates resumed, the units wait for the master's update. */
enum { DEFERRED_NONE, DEFERRED_WRITTEN, DEFERRED_RELEASED };
static volatile bool    deferred_mode  = false;
static volatile uint8_t deferred_state = DEFERRED_NONE;

static void _hrtim_units_on_master_update(void)
{
    for (uint8_t channel = PWMA; channel <= PWMF; channel++)
    {
        hrtim_tu_t tu = tu_channel[channel]->pwm_conf.pwm_tu;
        unit_update_trig[channel] = LL_HRTIM_TIM_GetUpdateTrig(HRTIM1, tu);
        LL_HRTIM_TIM_SetUpdateTrig(HRTIM1, tu, LL_HRTIM_UPDATETRIG_MASTER);
    }
}

static void _hrtim_units_own_update(void)
{
    for (uint8_t channel = PWMA; channel <= PWMF; channel++)
    {
        LL_HRTIM_TIM_SetUpdateTrig(HRTIM1,
                                   tu_channel[channel]->pwm_conf.pwm_tu,
                                   unit_update_trig[channel]);
    }
}

void hrtim_frequency_deferred_tick(void)
{
    if (deferred_state == DEFERRED_RELEASED)
    {
        /* The master's update transferred the change: give the units their
         * own updates back. Else wait for the next tick. */
        if (LL_HRTIM_IsActiveFlag_UPDATE(HRTIM1, LL_HRTIM_TIMER_MASTER))
        {
            _hrtim_units_own_update();
            deferred_state = DEFERRED_NONE;
        }
    }
    else if (deferred_state == DEFERRED_WRITTEN)
    {
        LL_HRTIM_ClearFlag_UPDATE(HRTIM1, LL_HRTIM_TIMER_MASTER);
        LL_HRTIM_ResumeUpdate(HRTIM1, LL_HRTIM_TIMER_ALL);
        deferred_state = DEFERRED_RELEASED;
    }
}

void hrtim_frequency_deferred_set(bool on)
{
    if (on)
    {
        deferred_mode = true;
        return;
    }
    /* The task stops: no tick will release a waiting change. Release it now
     * and wait for the master's update (at most one master period, about
     * 12 us at the lowest frequency). */
    deferred_mode = false;
    hrtim_frequency_deferred_tick();
    for (uint32_t us = 0U; (deferred_state != DEFERRED_NONE) && (us < 100U); us++)
    {
        k_busy_wait(1U);
        hrtim_frequency_deferred_tick();
    }
    if (deferred_state != DEFERRED_NONE)
    {
        _hrtim_units_own_update();
        deferred_state = DEFERRED_NONE;
    }
}

void _hrtim_callback()
{
    /* The master's update event that ran this interrupt also transferred a
     * pending frequency change, unless updates were still suspended while
     * it was written: give the timing units their own updates back. */
    if (frequency_switch_pending &&
        (HRTIM1->sCommonRegs.CR1 & HRTIM_CR1_MUDIS) == 0U)
    {
        _hrtim_units_own_update();
        frequency_switch_pending = false;
    }

    if (LL_HRTIM_GetSyncInSrc(HRTIM1) == LL_HRTIM_SYNCIN_SRC_NONE)
    {
        LL_HRTIM_ClearFlag_REP(HRTIM1, LL_HRTIM_TIMER_MASTER);
    }

    if (LL_HRTIM_GetSyncInSrc(HRTIM1) == LL_HRTIM_SYNCIN_SRC_EXTERNAL_EVENT)
    {
        LL_HRTIM_ClearFlag_SYNC(HRTIM1);
    }

    if (LL_HRTIM_GetSyncOutConfig(HRTIM1) == LL_HRTIM_SYNCOUT_POSITIVE_PULSE)
    {
        /* In case of master communication mode, the master will send a
        synchronization pulse every control period allowing the slave to
        synchronize its control task execution to master control task execution */
        LL_GPIO_SetPinMode(GPIOB, LL_GPIO_PIN_1, LL_GPIO_MODE_ALTERNATE);

        hrtim_cycle_wait_us(1);

        LL_GPIO_SetPinMode(GPIOB, LL_GPIO_PIN_1, LL_GPIO_MODE_OUTPUT);
    }

    if (user_callback != NULL)
    {
        user_callback();
    }
}

/**
 * @brief PRIVATE FUNCTION - Initialize external events for comparator-triggered 
 *        synchronization used in the current-mode control.
 *
 * This function configures the HRTIM external event inputs (`EEV4` and `EEV5`)
 * to respond to the outputs of comparators `COMP1` and `COMP3`, respectively.
 * These external events are used to implement the current-mode control.
 *
 * - Configures external event 4 (`EEV4`) to be sourced from `COMP1` output.
 *
 * - Sets `EEV4` polarity to active high, sensitivity to level, and disables 
 *   fastvmode.
 *
 * - Configures external event 5 (`EEV5`) to be sourced from `COMP3` output.
 *
 * - Sets `EEV5` polarity to active high, sensitivity to level, and disables 
 *   fast mode.
 *
 */
void _CM_init_EEV(void)
{
    /* Initialization of external event 4 linked to COMP1 output */
    LL_HRTIM_EE_SetSrc(HRTIM1,
                       LL_HRTIM_EVENT_4,
                       LL_HRTIM_EEV4SRC_COMP1_OUT);

    LL_HRTIM_EE_SetPolarity(HRTIM1,
                            LL_HRTIM_EVENT_4,
                            LL_HRTIM_EE_POLARITY_HIGH);

    LL_HRTIM_EE_SetSensitivity(HRTIM1,
                               LL_HRTIM_EVENT_4,
                               LL_HRTIM_EE_SENSITIVITY_LEVEL);

    LL_HRTIM_EE_SetFastMode(HRTIM1,
                            LL_HRTIM_EVENT_4,
                            LL_HRTIM_EE_FASTMODE_DISABLE);

    /* Initialization of external event 5 linked to COMP3 output */
    LL_HRTIM_EE_SetSrc(HRTIM1, LL_HRTIM_EVENT_5, LL_HRTIM_EEV5SRC_COMP3_OUT);
    LL_HRTIM_EE_SetPolarity(HRTIM1,
                            LL_HRTIM_EVENT_5,
                            LL_HRTIM_EE_POLARITY_HIGH);

    LL_HRTIM_EE_SetSensitivity(HRTIM1,
                               LL_HRTIM_EVENT_5,
                               LL_HRTIM_EE_SENSITIVITY_LEVEL);

    LL_HRTIM_EE_SetFastMode(HRTIM1,
                            LL_HRTIM_EVENT_5,
                            LL_HRTIM_EE_FASTMODE_DISABLE);
}

/**
 * @brief PRIVATE FUNCTION - Initialize the HRTIM master timer.
 *
 * This function performs full initialization of the master timer used
 * in the high-resolution timer (HRTIM) block.
 *
 * - Calls the clock setup routine for enabling HRTIM clocks.
 *
 * - Computes and sets the timer prescaler and period for the desired
 *   output frequency.
 *
 * - Configures the master timer in continuous mode with preload enabled
 *   and updates triggered on repetition events.
 *
 * - Sets the period registers to define the PWM frequency.
 *
 * - Enables the master timer counter.
 *
 * - Flags the unit as active in the configuration structure.
 *
 */
void _init_master()
{
    /* HRTIM clock initialization */
    _clk_init();

    /* The master may already count for the ADC triggers
     * (hrtim_master_run_for_adc_triggers()): the prescaler is written with
     * the counter stopped. */
    LL_HRTIM_TIM_CounterDisable(HRTIM1, LL_HRTIM_TIMER_MASTER);

    /* At start-up, it is mandatory to initialize first the prescaler
     * bitfields before writing the compare and period registers. */
    timerMaster.pwm_conf.frequency =
        _period_ckpsc(timerMaster.pwm_conf.frequency, &timerMaster, 1);

    /* master timer prescaler init */
    LL_HRTIM_TIM_SetPrescaler(HRTIM1,
                              LL_HRTIM_TIMER_MASTER,
                              timerMaster.pwm_conf.ckpsc);

    /* Master timer initialization */
    /* continuous mode, preload enabled on repetition event */
    LL_HRTIM_TIM_SetCounterMode(HRTIM1,
                                LL_HRTIM_TIMER_MASTER,
                                LL_HRTIM_MODE_CONTINUOUS);

    LL_HRTIM_TIM_EnablePreload(HRTIM1, LL_HRTIM_TIMER_MASTER);

    LL_HRTIM_TIM_SetUpdateTrig(HRTIM1,
                               LL_HRTIM_TIMER_MASTER,
                               LL_HRTIM_UPDATETRIG_REPETITION);

    /* Configure the PWM frequency by setting the period registers */
    LL_HRTIM_TIM_SetPeriod(HRTIM1,
                           LL_HRTIM_TIMER_MASTER,
                           timerMaster.pwm_conf.period);

    /* Enable counter */
    LL_HRTIM_TIM_CounterEnable(HRTIM1, LL_HRTIM_TIMER_MASTER);

    timerMaster.pwm_conf.unit_on = UNIT_ON;
}

void hrtim_master_run_for_adc_triggers(void)
{
    if ( (timerMaster.pwm_conf.unit_on == UNIT_ON) ||
         LL_HRTIM_TIM_IsCounterEnabled(HRTIM1, LL_HRTIM_TIMER_MASTER) )
    {
        return;
    }

    _clk_init();

    /* 10 kHz, not the PWM default (200 kHz): data acquisition may dispatch
     * with one DMA interrupt per sequence, and 200 kHz of them starve the
     * CPU (ADR 0009; L0-COM-20 stopped answering). The master stays "not
     * initialized" for the driver, so the first timing unit set-up
     * reprograms it at the application's frequency, as without this call. */
    uint32_t period = (hrtim_get_apb2_clock() / 10000U) * 32U;   /* in t_hrck */
    uint32_t ckpsc = (_msb(period) > 15) ? _msb(period) - 15 : 0;
    period >>= ckpsc;

    LL_HRTIM_TIM_SetPrescaler(HRTIM1, LL_HRTIM_TIMER_MASTER, ckpsc);
    LL_HRTIM_TIM_SetCounterMode(HRTIM1, LL_HRTIM_TIMER_MASTER,
                                LL_HRTIM_MODE_CONTINUOUS);
    LL_HRTIM_TIM_SetPeriod(HRTIM1, LL_HRTIM_TIMER_MASTER, period);
    LL_HRTIM_TIM_CounterEnable(HRTIM1, LL_HRTIM_TIMER_MASTER);
}

/* Public functions */

/* return bus clock prescaler */
int hrtim_get_apb2_clock()
{
    int prescaler = 1;

    switch (LL_RCC_GetAPB2Prescaler())
    {
    case RCC_CFGR_PPRE2_DIV1:
        prescaler = 1;
        break;
    case RCC_CFGR_PPRE2_DIV2:
        prescaler = 2;
        break;
    case RCC_CFGR_PPRE2_DIV4:
        prescaler = 4;
        break;
    case RCC_CFGR_PPRE2_DIV8:
        prescaler = 8;
        break;
    case RCC_CFGR_PPRE2_DIV16:
        prescaler = 16;
        break;
    }

    return CONFIG_SYS_CLOCK_HW_CYCLES_PER_SEC / prescaler;
}

void hrtim_init_default_all()
{
    for (uint8_t tu_count = 0; tu_count < HRTIM_CHANNELS; tu_count++)
    {
        if (tu_channel[tu_count]->pwm_conf.unit_on == false)
        {
            /* sets up the pwm variables of the timing units */
            tu_channel[tu_count]->pwm_conf.pwm_tu = list_tu[tu_count];
            tu_channel[tu_count]->pwm_conf.duty_cycle = 0;

            tu_channel[tu_count]->pwm_conf.frequency =
                timerMaster.pwm_conf.frequency;

            tu_channel[tu_count]->pwm_conf.fall_dead_time = TU_DEFAULT_DT;
            tu_channel[tu_count]->pwm_conf.period = TU_DEFAULT_PERIOD;
            tu_channel[tu_count]->pwm_conf.rise_dead_time = TU_DEFAULT_DT;
            tu_channel[tu_count]->pwm_conf.ckpsc = 0;
            tu_channel[tu_count]->pwm_conf.pwm_mode = VOLTAGE_MODE;

            tu_channel[tu_count]->pwm_conf.external_trigger =
                tu_external_trig[tu_count];

            /* sets up the phase shift variables of the timing units */
            tu_channel[tu_count]->phase_shift.value = 0;
            tu_channel[tu_count]->phase_shift.compare_tu =
                phase_shift_compare_units[tu_count];
            tu_channel[tu_count]->phase_shift.reset_trig =
                phase_shift_reset_trig[tu_count];

            /* sets up the gpio variables of the timing units */
            tu_channel[tu_count]->gpio_conf.OUT_H =
                tu_output_high[tu_count];
            tu_channel[tu_count]->gpio_conf.switch_H.Pin =
                switch_H_pin[tu_count];
            tu_channel[tu_count]->gpio_conf.switch_H.Mode =
                LL_GPIO_MODE_ALTERNATE;
            tu_channel[tu_count]->gpio_conf.switch_H.Speed =
                LL_GPIO_SPEED_FREQ_VERY_HIGH;
            tu_channel[tu_count]->gpio_conf.switch_H.OutputType =
                LL_GPIO_OUTPUT_PUSHPULL;
            tu_channel[tu_count]->gpio_conf.switch_H.Pull =
                LL_GPIO_PULL_NO;
            tu_channel[tu_count]->gpio_conf.switch_H.Alternate =
                alternate_function[tu_count];

            tu_channel[tu_count]->gpio_conf.OUT_L =
                tu_output_low[tu_count];
            tu_channel[tu_count]->gpio_conf.switch_L.Pin =
                switch_L_pin[tu_count];
            tu_channel[tu_count]->gpio_conf.switch_L.Mode =
                LL_GPIO_MODE_ALTERNATE;
            tu_channel[tu_count]->gpio_conf.switch_L.Speed =
                LL_GPIO_SPEED_FREQ_VERY_HIGH;
            tu_channel[tu_count]->gpio_conf.switch_L.OutputType =
                LL_GPIO_OUTPUT_PUSHPULL;
            tu_channel[tu_count]->gpio_conf.switch_L.Pull =
                LL_GPIO_PULL_NO;
            tu_channel[tu_count]->gpio_conf.switch_L.Alternate =
                alternate_function[tu_count];

            tu_channel[tu_count]->gpio_conf.tu_gpio_CLK = clk_gpio[tu_count];
            tu_channel[tu_count]->gpio_conf.unit = unit[tu_count];

            /* sets up the switching convention variables of the timing units */
            tu_channel[tu_count]->switch_conv.set_H   = SET_PER;
            tu_channel[tu_count]->switch_conv.reset_H = RST_CMP1;
            tu_channel[tu_count]->switch_conv.set_L   = SET_CMP1;
            tu_channel[tu_count]->switch_conv.reset_L = RST_PER;

            tu_channel[tu_count]->switch_conv.convention = conv_PWMx1;
            tu_channel[tu_count]->pwm_conf.duty_swap = false;


            tu_channel[tu_count]->comp_usage.cmp1 = FREE;
            tu_channel[tu_count]->comp_usage.cmp1_value = 0;
            tu_channel[tu_count]->comp_usage.cmp2 = FREE;
            tu_channel[tu_count]->comp_usage.cmp2_value = 0;
            tu_channel[tu_count]->comp_usage.cmp3 = FREE;
            tu_channel[tu_count]->comp_usage.cmp3_value = 0;
            tu_channel[tu_count]->comp_usage.cmp4 = FREE;
            tu_channel[tu_count]->comp_usage.cmp4_value = 0;

            /* sets up the adc events variables of the timing units */
            tu_channel[tu_count]->adc_hrtim.adc_event =
                tu_adc_events[tu_count];
            tu_channel[tu_count]->adc_hrtim.adc_source =
                tu_adc_source[tu_count];
            tu_channel[tu_count]->adc_hrtim.adc_trigger =
                tu_adc_trigger[tu_count];
            tu_channel[tu_count]->adc_hrtim.adc_rollover = EdgeTrigger_up;

            /* timer initialized */
            tu_channel[tu_count]->pwm_conf.unit_on = true;
        }
    }
}

uint16_t hrtim_tu_init(hrtim_tu_number_t tu_number)
{
    if (tu_channel[tu_number]->pwm_conf.unit_on == false)
    {
        /* default initialization for all timing unit */
        hrtim_init_default_all();
    }

    if (timerMaster.pwm_conf.unit_on == UNIT_OFF)
    {
        /* if master timer not initialized, we initialize it */
        _init_master();
    }

    if (tu_channel[tu_number]->pwm_conf.pwm_mode == CURRENT_MODE)
    {
        /* if we are in current mode, only lft_aligned is supported */
        tu_channel[tu_number]->pwm_conf.modulation = Lft_aligned;
    }
    /* setting the adc roll-over mode on period event
       in center-aligned modulation */
    if (tu_channel[tu_number]->pwm_conf.modulation == UpDwn)
    {
        LL_HRTIM_TIM_SetADCRollOverMode(HRTIM1,
                                tu_channel[tu_number]->pwm_conf.pwm_tu,
                                tu_channel[tu_number]->adc_hrtim.adc_rollover);
    }


    /* Timer initialization for leg 1 */
    /* initialize timing unit */
    hrtim_tu_gpio_init(tu_number);
    /* Set the dead time. Note: this must be done before enable counter */
    hrtim_dt_init(tu_number);
    /* Enable counter   */
    hrtim_cnt_en(tu_number);
    /* Set the timer reset trigger event  */
    hrtim_rst_evt_en(tu_number, tu_channel[tu_number]->phase_shift.reset_trig);
    /* We initialize the phase shift to 0,
       all the timer will reset on master timer reset event */
    hrtim_phase_shift_set(tu_number, 0);

    if (tu_channel[tu_number]->pwm_conf.modulation ==
            UpDwn &&
            tu_channel[tu_number]->pwm_conf.pwm_mode == VOLTAGE_MODE)
    {
        /* If we are in voltage mode AND Center aligned */
        tu_channel[tu_number]->switch_conv.set_H   = SET_NONE;
        tu_channel[tu_number]->switch_conv.reset_H = RST_CMP1;
        tu_channel[tu_number]->switch_conv.set_L   = SET_CMP1;
        tu_channel[tu_number]->switch_conv.reset_L = RST_NONE;
        tu_channel[tu_number]->comp_usage.cmp1 = USED;

    }

    else if (tu_channel[tu_number]->pwm_conf.pwm_mode == CURRENT_MODE)
    {
        /* If we are in current mode */

        /* External event initialization */
        _CM_init_EEV();

        /* Dual DAC trigger initialization */
        DualDAC_init(tu_number);

        /* Set the duty_cycle max with comparator 1  */
        LL_HRTIM_TIM_SetCompare1(HRTIM1,
                                 tu_channel[tu_number]->pwm_conf.pwm_tu,
                                 tu_channel[tu_number]->pwm_conf.duty_max_user);

        tu_channel[tu_number]->comp_usage.cmp1 = USED;

        /* Set the number of step with comparator 2 */
        /* dividing by 100 to have hundred steps */
        uint32_t Sawtooth_step = tu_channel[tu_number]->pwm_conf.period / 100;

        LL_HRTIM_TIM_SetCompare2(HRTIM1,
                                 tu_channel[tu_number]->pwm_conf.pwm_tu,
                                 Sawtooth_step);

        tu_channel[tu_number]->comp_usage.cmp2 = USED;

        /* Compare 4 is used to set the PWM. A small delay is required from
        the beginning of the switching period as if the comparator trip event
        must be cleared before the output can be set HIGH by one of the set
        sources. a raw value of 1088 represents 200ns when resolution is 184ps.
        see AN5497. */
        LL_HRTIM_TIM_SetCompare4(HRTIM1,
                                 tu_channel[tu_number]->pwm_conf.pwm_tu,
                                 1088);
        tu_channel[tu_number]->comp_usage.cmp4 = USED;

        tu_channel[tu_number]->switch_conv.set_H = SET_CMP4;
        tu_channel[tu_number]->switch_conv.reset_H =
            (RST_CMP1 | tu_channel[tu_number]->pwm_conf.external_trigger);
        tu_channel[tu_number]->switch_conv.set_L =
            (SET_CMP1 | tu_channel[tu_number]->pwm_conf.external_trigger);
        tu_channel[tu_number]->switch_conv.reset_L = RST_CMP4;
    }

    hrtim_cmpl_pwm_out(tu_number);

    /* returns the period of the timing unit */
    return tu_channel[tu_number]->pwm_conf.period;
}

hrtim_tu_ON_OFF_t hrtim_get_status(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.unit_on;
}

void hrtim_tu_gpio_init(hrtim_tu_number_t tu_number)
{
    uint32_t freq_mult = 1;

    /* Disable output first for initialization */
    LL_HRTIM_DisableOutput(HRTIM1, tu_channel[tu_number]->gpio_conf.OUT_H);
    LL_HRTIM_DisableOutput(HRTIM1, tu_channel[tu_number]->gpio_conf.OUT_L);

    /* Fault level of both outputs: the leg's safe state (ADR 0009), inactive
     * by default. An output whose fault state is "no action" ignores the fault
     * inputs and the system fault (RM0440 §27.3.15), and the level is fixed
     * once the timer runs, so this is set before the counter is enabled. */
    uint32_t fault_out1, fault_out2;
    hrtim_safety_fault_levels(tu_number, &fault_out1, &fault_out2);
    LL_HRTIM_OUT_SetFaultState(HRTIM1, tu_channel[tu_number]->gpio_conf.OUT_H, fault_out1);
    LL_HRTIM_OUT_SetFaultState(HRTIM1, tu_channel[tu_number]->gpio_conf.OUT_L, fault_out2);

    /* GPIO initialization */
    LL_AHB2_GRP1_EnableClock(tu_channel[tu_number]->gpio_conf.tu_gpio_CLK);

    LL_GPIO_Init(tu_channel[tu_number]->gpio_conf.unit,
                 &(tu_channel[tu_number]->gpio_conf.switch_H));

    LL_GPIO_Init(tu_channel[tu_number]->gpio_conf.unit,
                 &(tu_channel[tu_number]->gpio_conf.switch_L));

    /* At start-up, it is mandatory to initialize first the prescaler
     * bitfields before writing the compare and period registers. */
    if (tu_channel[tu_number]->pwm_conf.modulation == UpDwn &&
            tu_channel[tu_number]->pwm_conf.pwm_mode == VOLTAGE_MODE)
        {
            freq_mult = 2;
        }

    /* The up-down counter runs at twice the switching frequency, but
     * pwm_conf.frequency keeps the switching frequency: storing the counter
     * frequency doubled the PWM frequency at each further init of the unit. */
    tu_channel[tu_number]->pwm_conf.frequency =
        _period_ckpsc(freq_mult * tu_channel[tu_number]->pwm_conf.frequency,
                      tu_channel[tu_number], freq_mult) / freq_mult;

    LL_HRTIM_TIM_SetPrescaler(HRTIM1,
                              tu_channel[tu_number]->pwm_conf.pwm_tu,
                              tu_channel[tu_number]->pwm_conf.ckpsc);

    /* timer initialization */
    /* continuous mode, preload enabled on repetition event */

    LL_HRTIM_TIM_SetCounterMode(HRTIM1,
                                tu_channel[tu_number]->pwm_conf.pwm_tu,
                                LL_HRTIM_MODE_CONTINUOUS);

    LL_HRTIM_TIM_EnablePreload(HRTIM1,
                               tu_channel[tu_number]->pwm_conf.pwm_tu);

    LL_HRTIM_TIM_SetUpdateTrig(HRTIM1,
                               tu_channel[tu_number]->pwm_conf.pwm_tu,
                               LL_HRTIM_UPDATETRIG_REPETITION);

    /* Set the counting mode, left aligned or up-down (center aligned) */
    LL_HRTIM_TIM_SetCountingMode(HRTIM1,
                                 tu_channel[tu_number]->pwm_conf.pwm_tu,
                                 tu_channel[tu_number]->pwm_conf.modulation);

    /* Configure the PWM frequency by setting the period registers */
    LL_HRTIM_TIM_SetPeriod(HRTIM1,
                           tu_channel[tu_number]->pwm_conf.pwm_tu,
                           tu_channel[tu_number]->pwm_conf.period);
}

void hrtim_out_dis(hrtim_tu_number_t tu_number)
{
    LL_HRTIM_DisableOutput(HRTIM1, tu_channel[tu_number]->gpio_conf.OUT_H);
    LL_HRTIM_DisableOutput(HRTIM1, tu_channel[tu_number]->gpio_conf.OUT_L);
}

/**
 * @brief Fault level of the two outputs of a timing unit: the safety module
 *        overrides it with the leg's safe state (ADR 0009). Default: inactive.
 */
__attribute__((weak)) void hrtim_safety_fault_levels(hrtim_tu_number_t tu_number,
                                                     uint32_t *out1, uint32_t *out2)
{
    (void)tu_number;
    *out1 = LL_HRTIM_OUT_FAULTSTATE_INACTIVE;
    *out2 = LL_HRTIM_OUT_FAULTSTATE_INACTIVE;
}

#ifdef CONFIG_OWNTECH_SAFETY_TIMING_PROBES
/* Timing tests only (issue #27): the interrupt-locked window of the gate. */
#include "safety_timing.h"
#define GATE_LOCK_START() uint32_t gate_c0 = DWT->CYCCNT
#define GATE_LOCK_END() do { uint32_t d = DWT->CYCCNT - gate_c0; \
        if (d > g_safety_timing.gate_lock_max) g_safety_timing.gate_lock_max = d; } while (0)
#else
#define GATE_LOCK_START() ((void)0)
#define GATE_LOCK_END() ((void)0)
#endif

/**
 * @brief Safety gate called before any output is enabled. The safety module
 *        overrides it to arm CPU supervision and to refuse while a fault is
 *        latched (ADR 0009). Without the safety module, outputs are allowed.
 * @return true if the outputs may be enabled.
 */
__attribute__((weak)) bool hrtim_safety_output_enable_allowed(void)
{
    return true;
}

/* The safety gate may arm the protection first, which takes milliseconds
 * during which an interrupt (the software check in the control task) can
 * latch a fault and stop every output. The gate is therefore asked again with
 * interrupts locked, so that no fault latched after the answer is followed by
 * an enable (ADR 0009). The second call is short: everything is armed. */
void hrtim_out_en(hrtim_tu_number_t tu_number)
{
    if (!hrtim_safety_output_enable_allowed()) return;
    unsigned int key = irq_lock();
    GATE_LOCK_START();
    if (hrtim_safety_output_enable_allowed())
    {
        LL_HRTIM_EnableOutput(HRTIM1, tu_channel[tu_number]->gpio_conf.OUT_H);
        LL_HRTIM_EnableOutput(HRTIM1, tu_channel[tu_number]->gpio_conf.OUT_L);
    }
    GATE_LOCK_END();
    irq_unlock(key);
}

void hrtim_out_dis_single(hrtim_output_units_t PWM_OUT)
{
    LL_HRTIM_DisableOutput(HRTIM1, PWM_OUT);
}

void hrtim_out_en_single(hrtim_output_units_t PWM_OUT)
{
    if (!hrtim_safety_output_enable_allowed()) return;
    unsigned int key = irq_lock();
    GATE_LOCK_START();   /* see hrtim_out_en() */
    if (hrtim_safety_output_enable_allowed())
    {
        LL_HRTIM_EnableOutput(HRTIM1, PWM_OUT);
    }
    GATE_LOCK_END();
    irq_unlock(key);
}

void hrtim_set_modulation(hrtim_tu_number_t tu_number, hrtim_cnt_t modulation)
{
    tu_channel[tu_number]->pwm_conf.modulation = modulation;
}

hrtim_cnt_t hrtim_get_modulation(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.modulation;
}

void hrtim_set_switch_convention(hrtim_tu_number_t tu_number,
                                 hrtim_switch_convention_t convention)
{
    tu_channel[tu_number]->switch_conv.convention = convention;
}

hrtim_switch_convention_t hrtim_get_switch_convention(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->switch_conv.convention;
}

void hrtim_cmpl_pwm_out(hrtim_tu_number_t tu_number)
{
    /* Sets the events for the upper switch and bottom switch as reversed 
       This enables changing conventions by swapping. */

    LL_HRTIM_OUT_SetOutputSetSrc(HRTIM1,
        tu_channel[tu_number]->gpio_conf.OUT_H,
        tu_channel[tu_number]->switch_conv.set_H);

    LL_HRTIM_OUT_SetOutputResetSrc(HRTIM1,
        tu_channel[tu_number]->gpio_conf.OUT_H,
        tu_channel[tu_number]->switch_conv.reset_H);

    LL_HRTIM_OUT_SetOutputSetSrc(HRTIM1,
        tu_channel[tu_number]->gpio_conf.OUT_L,
        tu_channel[tu_number]->switch_conv.set_L);

    LL_HRTIM_OUT_SetOutputResetSrc(HRTIM1,
        tu_channel[tu_number]->gpio_conf.OUT_L,
        tu_channel[tu_number]->switch_conv.reset_L);    

    /* The base convention (no swap) is the upper switch  */
    if(tu_channel[tu_number]->switch_conv.convention == PWMx1){
        LL_HRTIM_DisableSwapOutputs(HRTIM1,
            tu_channel[tu_number]->pwm_conf.pwm_tu);
    }else{
        LL_HRTIM_EnableSwapOutputs(HRTIM1,
            tu_channel[tu_number]->pwm_conf.pwm_tu);
    }    
}


void hrtim_frequency_set(uint32_t frequency_set, uint32_t frequency_min)
{
    HRTIM_MINIM_FREQUENCY = frequency_min;

    timerMaster.pwm_conf.frequency = frequency_set;
    tu_channel[PWMA]->pwm_conf.frequency = frequency_set;
    tu_channel[PWMB]->pwm_conf.frequency = frequency_set;
    tu_channel[PWMC]->pwm_conf.frequency = frequency_set;
    tu_channel[PWMD]->pwm_conf.frequency = frequency_set;
    tu_channel[PWME]->pwm_conf.frequency = frequency_set;
    tu_channel[PWMF]->pwm_conf.frequency = frequency_set;

    timerMaster.pwm_conf.min_frequency = frequency_min;
    tu_channel[PWMA]->pwm_conf.min_frequency = frequency_min;
    tu_channel[PWMB]->pwm_conf.min_frequency = frequency_min;
    tu_channel[PWMC]->pwm_conf.min_frequency = frequency_min;
    tu_channel[PWMD]->pwm_conf.min_frequency = frequency_min;
    tu_channel[PWME]->pwm_conf.min_frequency = frequency_min;
    tu_channel[PWMF]->pwm_conf.min_frequency = frequency_min;
}

inline uint16_t hrtim_period_Master_get()
{
    return timerMaster.pwm_conf.period;
}

inline uint16_t  hrtim_period_get(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.period;
}

uint32_t hrtim_period_Master_get_us()
{
    return timerMaster.pwm_conf.period *
           HRTIM_CLK_RESOLUTION *
           (1<<timerMaster.pwm_conf.ckpsc);
}

uint32_t hrtim_period_get_us(hrtim_tu_number_t tu_number)
{
    uint32_t mult = 1;
    if (tu_channel[tu_number]->pwm_conf.modulation == UpDwn)
    {
        mult = 2;
    }

    return tu_channel[tu_number]->pwm_conf.period *
           HRTIM_CLK_RESOLUTION *
           mult *
           (1<<timerMaster.pwm_conf.ckpsc);
}

/* CMP1, CMP2 and CMP3 must not be changed in current mode since they are used */
void hrtim_tu_cmp_set(hrtim_tu_number_t tu_number, hrtim_cmp_t cmp, uint16_t value)
{
    switch (cmp)
    {
    case CMP1xR:
        if (tu_channel[tu_number]->pwm_conf.pwm_mode != CURRENT_MODE)
        {
            HRTIM1->sTimerxRegs[tu_number].CMP1xR = value;
            // LL_HRTIM_TIM_SetCompare1(HRTIM1,
            //                          tu_channel[tu_number]->pwm_conf.pwm_tu,
            //                          value);
            tu_channel[tu_number]->comp_usage.cmp1 = USED;
            tu_channel[tu_number]->comp_usage.cmp1_value = value;
        }
        break;
    case CMP2xR:
        if (tu_channel[tu_number]->pwm_conf.pwm_mode != CURRENT_MODE)
        {
            HRTIM1->sTimerxRegs[tu_number].CMP2xR = value;
            // LL_HRTIM_TIM_SetCompare2(HRTIM1,
            //                          tu_channel[tu_number]->pwm_conf.pwm_tu,
            //                          value);
            tu_channel[tu_number]->comp_usage.cmp2 = USED;
            tu_channel[tu_number]->comp_usage.cmp2_value = value;
        }
        break;
    case CMP3xR:
        HRTIM1->sTimerxRegs[tu_number].CMP3xR = value;
        // LL_HRTIM_TIM_SetCompare3(HRTIM1,
        //                          tu_channel[tu_number]->pwm_conf.pwm_tu,
        //                          value);
        tu_channel[tu_number]->comp_usage.cmp3 = USED;
        tu_channel[tu_number]->comp_usage.cmp3_value = value;
        break;
    case CMP4xR:
        if (tu_channel[tu_number]->pwm_conf.pwm_mode != CURRENT_MODE)
        {
            HRTIM1->sTimerxRegs[tu_number].CMP4xR = value;
            // LL_HRTIM_TIM_SetCompare4(HRTIM1,
            //                          tu_channel[tu_number]->pwm_conf.pwm_tu,
            //                          value);
            tu_channel[tu_number]->comp_usage.cmp4 = USED;
            tu_channel[tu_number]->comp_usage.cmp4_value = value;
        }
        break;
    default:
        break;
    }
}

void hrtim_master_cmp_set(hrtim_cmp_t cmp, uint16_t value)
{
    switch (cmp)
    {
    case MCMP1R:
        LL_HRTIM_TIM_SetCompare1(HRTIM1, LL_HRTIM_TIMER_MASTER, value);
        timerMaster.comp_usage.cmp1 = USED;
        timerMaster.comp_usage.cmp1_value = value;
        break;
    case MCMP2R:
        LL_HRTIM_TIM_SetCompare2(HRTIM1, LL_HRTIM_TIMER_MASTER, value);
        timerMaster.comp_usage.cmp2 = USED;
        timerMaster.comp_usage.cmp2_value = value;
        break;
    case MCMP3R:
        LL_HRTIM_TIM_SetCompare3(HRTIM1, LL_HRTIM_TIMER_MASTER, value);
        timerMaster.comp_usage.cmp3 = USED;
        timerMaster.comp_usage.cmp3_value = value;
        break;
    case MCMP4R:
        LL_HRTIM_TIM_SetCompare4(HRTIM1, LL_HRTIM_TIMER_MASTER, value);
        timerMaster.comp_usage.cmp4 = USED;
        timerMaster.comp_usage.cmp4_value = value;
        break;
    default:
        break;
    }
}

void hrtim_pwm_mode_set(hrtim_tu_number_t tu_number, hrtim_pwm_mode_t mode)
{
    tu_channel[tu_number]->pwm_conf.pwm_mode = mode;
}

hrtim_pwm_mode_t hrtim_pwm_mode_get(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.pwm_mode;
}

void hrtim_eev_set(hrtim_tu_number_t tu_number, hrtim_external_trigger_t eev)
{
    tu_channel[tu_number]->pwm_conf.external_trigger = eev;
}

hrtim_external_trigger_t hrtim_eev_get(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.external_trigger;
}

/**
 *  The difference between hrtim_dt_set and hrtim_dt_init, is that the latter
 *  is called only once for computing the dead prescaler, after that it is not
 *  possible to change the prescaler and there is maximum value for the rising
 *  and falling dead time. hrtim_set_dt can change dynamically the dead time
 *  without stopping the PWM.
 */
void hrtim_dt_set(hrtim_tu_number_t tu_number, uint16_t rise_ns, uint16_t fall_ns)
{
    #if defined(CONFIG_SOC_SERIES_STM32F3X)
        uint32_t f_hrtim = hrtim_get_apb2_clock() * 2;
    #elif defined(CONFIG_SOC_SERIES_STM32G4X)
        uint32_t f_hrtim = hrtim_get_apb2_clock();
    #else
    #warning "unsupported stm32XX family"
    #endif
    /* updates the rise dead time on the structure */
    tu_channel[tu_number]->pwm_conf.rise_dead_time = rise_ns;
    /* updates the fall dead time on the structure */
    tu_channel[tu_number]->pwm_conf.fall_dead_time = fall_ns;

    uint16_t rise_dt = 0;
    uint16_t fall_dt = 0;
    uint32_t rise_ps = rise_ns * 1000;
    uint32_t fall_ps = fall_ns * 1000;
    /* Dead time prescaler */
    uint8_t dtpsc = (HRTIM1->sTimerxRegs[tu_number].DTxR>>10U)&(0x7);
    /* Dead time resolution (see table 222 of RM0440) */
    uint32_t t_dtg_ps = (1 << dtpsc) * 1000000 / ((f_hrtim * 8) / 1000000);
    /* calculate the register value based on desired deadtime in picoseconds */
    rise_dt = rise_ps / t_dtg_ps;

    if (rise_dt > 511)
    {
        rise_dt = 511;
    }
    /* calculate the register value based on desired deadtime in picoseconds */
    fall_dt = fall_ps / t_dtg_ps;

    if (fall_dt > 511)
    {
        fall_dt = 511;
    }
    /* Deadtime falling edge value */
    LL_HRTIM_DT_SetFallingValue(HRTIM1,
                                tu_channel[tu_number]->pwm_conf.pwm_tu,
                                fall_dt);

    /* Deadtime rising edge value */
    LL_HRTIM_DT_SetRisingValue(HRTIM1,
                               tu_channel[tu_number]->pwm_conf.pwm_tu,
                               rise_dt);
}

void hrtim_duty_cycle_set(hrtim_tu_number_t tu_number, uint16_t value)
{
    timer_hrtim_t *tu = tu_channel[tu_number];
    uint16_t minimum = tu->pwm_conf.duty_min;
    if (minimum == 0) {
        /* Frequency changes also visit timing units not yet configured. */
        minimum = HRTIM_MIN_PER_and_CMP_REG_VALUES[tu->pwm_conf.ckpsc];
    }
    /* Keep zero as a valid compare in both alignments. Suppress unsupported
     * nonzero compares before applying the existing near-full swap policy.
     * In particular, zero must stay zero even at the minimum legal period. */
    if (value != 0 && value < minimum) {
        value = 0;
    }
    uint16_t period = tu->pwm_conf.period;
    bool full = value != 0 && value >= period - 3U;
    /* Center-aligned: a nonzero compare closer to the period than the hardware
     * minimum also reverses the outputs (measured: PER - 40 fine, PER - 20
     * reversed at CKPSC 0). Round it up to full duty, as a too small compare
     * is rounded down to zero. */
    if (value != 0 && tu->pwm_conf.modulation == UpDwn &&
        period > 2U * minimum && value > period - minimum) {
        full = true;
    }
    uint16_t applied = full ? 0 : value;

    /* Zero and ordinary PWM share the original compare/preload path. */
    tu->pwm_conf.duty_cycle = applied;
    HRTIM1->sTimerxRegs[tu_number].CMP1xR = applied;
    if (tu->pwm_conf.duty_swap != full) {
        hrtim_output_hot_swap(tu_number);
    }
}


void hrtim_phase_shift_set(hrtim_tu_number_t tu_number, uint16_t shift)
{
    /* Timer A is the phase reference: it cannot be phase shifted.
       Leave its reset source (master period) untouched. */
    if (tu_channel[tu_number]->pwm_conf.pwm_tu == TIMA)
    {
        tu_channel[tu_number]->phase_shift.value = 0;
        return;
    }

    tu_channel[tu_number]->phase_shift.value = shift;

    hrtim_tu_t local_tu = tu_channel[tu_number]->pwm_conf.pwm_tu;
    hrtim_reset_trig_t rst_trg = tu_channel[tu_number]->phase_shift.reset_trig;

    uint32_t current_reset_trig = LL_HRTIM_TIM_GetResetTrig(HRTIM1, local_tu);
    uint32_t master_reset_trig = timerMaster.phase_shift.reset_trig;
    uint32_t updated_reset_trig = (current_reset_trig & ~master_reset_trig);

    /* Set reset comparator for phase positioning */
    if (shift)
    {
        LL_HRTIM_TIM_SetResetTrig(HRTIM1, local_tu, updated_reset_trig);

        switch (local_tu)
        {
        /* Timer A is the phase shift reference so it cannot be phase shifted */
        case TIMB: /* Timer B reset on timerA comp 2 */
            bool pwma_cmp2_free = (tu_channel[PWMA]->comp_usage.cmp2 != USED);
            bool pwma_lft_al = (tu_channel[PWMA]->pwm_conf.modulation != UpDwn); 
            
            if (pwma_cmp2_free && pwma_lft_al)
            {
                LL_HRTIM_TIM_SetCompare2(HRTIM1, TIMA, shift);
                /* if timA comp2 is used (e.g. in current mode)
                   and timA is not center-aligned we cannot phaseshift timB */
                LL_HRTIM_TIM_SetResetTrig(HRTIM1,local_tu,rst_trg);
            }
            else
            {
                /* the reset of timerB is on master PER event */
                LL_HRTIM_TIM_SetResetTrig(HRTIM1,local_tu,master_reset_trig);
            }
            break;
        case TIMC: /* Timer C reset on master cmp2 */
            LL_HRTIM_TIM_SetCompare2(HRTIM1, MSTR, shift);
            LL_HRTIM_TIM_SetResetTrig(HRTIM1,local_tu,rst_trg);
        break;
        case TIMD: /* Timer D reset on master cmp3 */
            LL_HRTIM_TIM_SetCompare3(HRTIM1, MSTR, shift);
            LL_HRTIM_TIM_SetResetTrig(HRTIM1,local_tu,rst_trg);
            break;
        case TIME: /* Timer E reset on master cmp4 */
            LL_HRTIM_TIM_SetCompare4(HRTIM1, MSTR, shift);
            LL_HRTIM_TIM_SetResetTrig(HRTIM1,local_tu,rst_trg);
            break;
        case TIMF: /* Timer F reset on master cmp1 */
            LL_HRTIM_TIM_SetCompare1(HRTIM1, MSTR, shift);
            LL_HRTIM_TIM_SetResetTrig(HRTIM1,local_tu,rst_trg);
            break;
        default:
            break;
        }
    }
    else
    { 
        /* Handle cases where phase shift is 0 */
        hrtim_reset_trig_t local_tu_reset = tu_channel[tu_number]->phase_shift.reset_trig;

        /* Decide on the periods in counts, not on the stored frequencies:
         * both are rounded, and an up-down unit's frequency is rounded from
         * twice the master's, so they often differ by a few Hz while the
         * unit runs at the master's frequency (Core-staging#81). An up-down
         * unit's switching period is twice its counter period. The tolerance
         * is the rounding of the counter period, scaled the same way. */
        timer_hrtim_t *tu = tu_channel[tu_number];
        uint32_t mult = (tu->pwm_conf.modulation == UpDwn &&
                         tu->pwm_conf.pwm_mode == VOLTAGE_MODE) ? 2U : 1U;
        uint32_t master_per = (uint32_t)timerMaster.pwm_conf.period
                              << timerMaster.pwm_conf.ckpsc;
        uint32_t tu_per = ((uint32_t)tu->pwm_conf.period * mult)
                          << tu->pwm_conf.ckpsc;
        uint32_t tol = mult << tu->pwm_conf.ckpsc;

        /* Same frequency: equal periods; double frequency: the unit's
         * period is half the master's */
        bool same_freq = (tu_per + tol >= master_per) &&
                         (tu_per <= master_per + tol);
        bool double_freq = (2U * tu_per + 2U * tol >= master_per) &&
                           (2U * tu_per <= master_per + 2U * tol);

        if( same_freq || double_freq ) 
        {
            uint32_t clear_reset = current_reset_trig & ~local_tu_reset;
                /* shift == 0 and timing unit run at the same frequency as master */
            if (tu_channel[tu_number]->pwm_conf.pwm_tu != TIMA)
            {
                LL_HRTIM_TIM_SetResetTrig(HRTIM1,local_tu,clear_reset);
                LL_HRTIM_TIM_SetResetTrig(HRTIM1,local_tu,master_reset_trig);
            }
        }else{
            /* timing unit do not run at the same frequency as master so
            * phase positioning is not applicable */
            uint32_t clear_reset = current_reset_trig & ~master_reset_trig;
            LL_HRTIM_TIM_SetResetTrig(HRTIM1,local_tu,clear_reset);
        }
    }
}



/* This initialize the dead time prescaler, once done it can't be changed. */
void hrtim_dt_init(hrtim_tu_number_t tu_number)
{
    uint32_t rise_ps = tu_channel[tu_number]->pwm_conf.rise_dead_time * 1000;
    uint32_t fall_ps = tu_channel[tu_number]->pwm_conf.fall_dead_time * 1000;
/* t_dtg = (2^dtpsc) * (t_hrtim / 8)
 *       = (2^dtpsc) / (f_hrtim * 8) */
#if defined(CONFIG_SOC_SERIES_STM32F3X)
    uint32_t f_hrtim = hrtim_get_apb2_clock() * 2;
#elif defined(CONFIG_SOC_SERIES_STM32G4X)
    uint32_t f_hrtim = hrtim_get_apb2_clock();
#else
#warning "unsupported stm32XX family"
#endif

    /* Deadtime clock prescaler */
    uint8_t dtpsc = 0;
    uint16_t rise_dt = 0;
    uint16_t fall_dt = 0;
    /* intermediate gain for dead time calculation */
    uint32_t t_dtg_ps = (1 << dtpsc) * 1000000 / ((f_hrtim * 8) / 1000000);

    if(rise_ps >= fall_ps)
    {
        /* calculate the register value based on desired deadtime in picoseconds */
        rise_dt = rise_ps / t_dtg_ps;
        while (rise_dt > 511 && dtpsc < 7)
        {
            dtpsc++;
            t_dtg_ps = (1 << dtpsc) * 1000000 / ((f_hrtim * 8) / 1000000);
            rise_dt = rise_ps / t_dtg_ps;
        }
        if (rise_dt > 511)
        {
            rise_dt = 511;
        }
        /* calculate the register value based on desired deadtime in picoseconds */
        fall_dt = fall_ps / t_dtg_ps;

        while (fall_dt > 511 && dtpsc < 7)
        {
            dtpsc++;
            t_dtg_ps = (1 << dtpsc) * 1000000 / ((f_hrtim * 8) / 1000000);
            fall_dt = fall_ps / t_dtg_ps;
        }
        if (fall_dt > 511)
        {
            fall_dt = 511;
        }
    }
    else if(rise_ps < fall_ps){
        /* calculate the register value based on desired deadtime in picoseconds */
        fall_dt = fall_ps / t_dtg_ps;

        while (fall_dt > 511 && dtpsc < 7)
        {
            dtpsc++;
            t_dtg_ps = (1 << dtpsc) * 1000000 / ((f_hrtim * 8) / 1000000);
            fall_dt = fall_ps / t_dtg_ps;
        }
        if (fall_dt > 511)
        {
            fall_dt = 511;
        }
        /* calculate the register value based on desired deadtime in picoseconds */
        rise_dt = rise_ps / t_dtg_ps;

        while (rise_dt > 511 && dtpsc < 7)
        {
            dtpsc++;
            t_dtg_ps = (1 << dtpsc) * 1000000 / ((f_hrtim * 8) / 1000000);
            rise_dt = rise_ps / t_dtg_ps;
        }
        if (rise_dt > 511)
        {
            rise_dt = 511;
        }

    }

    /* Prescaler is in the 10th position of the dead time register */
    /* Deadtime clock prescaler */
    LL_HRTIM_DT_SetPrescaler(HRTIM1,
                             tu_channel[tu_number]->pwm_conf.pwm_tu,
                             dtpsc << 10U);

    /* Deadtime falling edge value */
    LL_HRTIM_DT_SetFallingValue(HRTIM1,
                                tu_channel[tu_number]->pwm_conf.pwm_tu,
                                fall_dt);

    /* Deadtime rising edge value */
    LL_HRTIM_DT_SetRisingValue(HRTIM1,
                               tu_channel[tu_number]->pwm_conf.pwm_tu,
                               rise_dt);

    /* Note: This parameter cannot be changed once the timer is operating
    (TxEN bit set) or if its outputs are enabled and set/reset by another timer. */
    LL_HRTIM_TIM_EnableDeadTime(HRTIM1, tu_channel[tu_number]->pwm_conf.pwm_tu);
}

void hrtim_burst_mode_init(void){

    /* No prescaler applied */
    LL_HRTIM_BM_SetPrescaler(HRTIM1, LL_HRTIM_BM_PRESCALER_DIV1);
    /* Burst mode is triggered in software and runs continuously
    until stopped by software. */
    LL_HRTIM_BM_SetTrig(HRTIM1, LL_HRTIM_BM_TRIG_NONE);
    /* Burst mode operate continuously when software triggered */
    LL_HRTIM_BM_SetMode(HRTIM1, LL_HRTIM_BM_MODE_CONTINOUS);

    for (uint8_t tu_count = 0; tu_count < HRTIM_CHANNELS; tu_count++){
        /* Burst mode clock source is synchronized with each individual timer
           to handle phase shift correctly */
        LL_HRTIM_BM_SetClockSrc(HRTIM1,
                                tu_channel[tu_count]->pwm_conf.burst_clk);
        /* For each PWM channel, set output inactive as idle mode*/
        LL_HRTIM_OUT_SetIdleMode(HRTIM1,
                                 tu_channel[tu_count]->gpio_conf.OUT_H,
                                 LL_HRTIM_OUT_IDLE_WHEN_BURST);
        LL_HRTIM_OUT_SetIdleMode(HRTIM1,
                                 tu_channel[tu_count]->gpio_conf.OUT_L,
                                 LL_HRTIM_OUT_IDLE_WHEN_BURST);

        /* Set burst mode "polarity" e.g means if active or inactive during
        idle times*/
        LL_HRTIM_OUT_SetIdleLevel(HRTIM1,
                                  tu_channel[tu_count]->pwm_conf.pwm_tu,
                                  LL_HRTIM_OUT_IDLELEVEL_INACTIVE);
    }

    /* Enable Burst mode */
    LL_HRTIM_BM_Enable(HRTIM1);
}

void hrtim_burst_set(int bm_cmp, int bm_per){
    /* Set the number of period inactive in burst mode*/
    LL_HRTIM_BM_SetCompare(HRTIM1, bm_cmp - 1 );
    /* Set the number of period of the burst pattern
    (active + inactive periods)*/
    LL_HRTIM_BM_SetPeriod(HRTIM1, bm_per - 1);
}

void hrtim_burst_start(void){
    /* Software trigger starting burst mode*/
    LL_HRTIM_BM_Start(HRTIM1);
}

void hrtim_burst_stop(void){
    /* Software trigger stopping burst mode*/
    LL_HRTIM_BM_Stop(HRTIM1);
}

void hrtim_burst_dis(void){
    /* making sure burst is stopped*/
    LL_HRTIM_BM_Stop(HRTIM1);
    LL_HRTIM_BM_Disable(HRTIM1);
}

void hrtim_cnt_en(hrtim_tu_number_t tu_number)
{
    LL_HRTIM_TIM_CounterEnable(HRTIM1, tu_channel[tu_number]->pwm_conf.pwm_tu);
}

void hrtim_cnt_dis(hrtim_tu_number_t tu_number)
{
    LL_HRTIM_TIM_CounterDisable(HRTIM1, tu_channel[tu_number]->pwm_conf.pwm_tu);
}

void hrtim_rst_evt_en(hrtim_tu_number_t tu_number, hrtim_reset_trig_t evt)
{
    LL_HRTIM_TIM_SetResetTrig(HRTIM1, tu_channel[tu_number]->pwm_conf.pwm_tu, evt);
}

void hrtim_rst_evt_dis(hrtim_tu_number_t tu_number, hrtim_reset_trig_t evt)
{
    LL_HRTIM_TIM_SetResetTrig(
                    HRTIM1,
                    tu_channel[tu_number]->pwm_conf.pwm_tu,
                        LL_HRTIM_TIM_GetResetTrig(
                            HRTIM1,
                            tu_channel[tu_number]->pwm_conf.pwm_tu)
                    & ~evt);
}

void hrtim_adc_trigger_set_postscaler(hrtim_tu_number_t tu_number, uint32_t ps_ratio)
{
    LL_HRTIM_SetADCPostScaler(HRTIM1,
                              tu_channel[tu_number]->adc_hrtim.adc_trigger,
                              ps_ratio);
}

void hrtim_adc_trigger_en(hrtim_tu_number_t tu_number)
{
    if (tu_channel[tu_number]->adc_hrtim.adc_trigger != ADCTRIG_NONE)
    {
        LL_HRTIM_SetADCTrigSrc(HRTIM1,
                               tu_channel[tu_number]->adc_hrtim.adc_trigger,
                               tu_channel[tu_number]->adc_hrtim.adc_source);
        LL_HRTIM_SetADCTrigUpdate(HRTIM1,
                               tu_channel[tu_number]->adc_hrtim.adc_trigger,
                               tu_channel[tu_number]->adc_hrtim.adc_event);
    }
}

void hrtim_adc_trigger_dis(hrtim_tu_number_t tu_number)
{
    LL_HRTIM_SetADCTrigSrc(
                HRTIM1,
                tu_channel[tu_number]->adc_hrtim.adc_trigger,
                    LL_HRTIM_GetADCTrigSrc(
                            HRTIM1,
                            tu_channel[tu_number]->adc_hrtim.adc_trigger)
                    & ~tu_channel[tu_number]->adc_hrtim.adc_source);
}

void hrtim_adc_trigger_set(hrtim_tu_number_t tu_number,
                          hrtim_adc_trigger_t adc_trig)
{
    tu_channel[tu_number]->adc_hrtim.adc_trigger = adc_trig;
}

hrtim_adc_trigger_t hrtim_adc_trigger_get(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->adc_hrtim.adc_trigger;
}

void hrtim_adc_rollover_set(hrtim_tu_number_t tu_number,
                            hrtim_adc_edgetrigger_t adc_rollover)
{
    tu_channel[tu_number]->adc_hrtim.adc_rollover = adc_rollover;
}

hrtim_adc_edgetrigger_t hrtim_adc_rollover_get(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->adc_hrtim.adc_rollover;
}

/* Index of a slave timing unit (TIMA..TIMF) in list_tu, -1 for MSTR */
static int _tu_index(hrtim_tu_t tu)
{
    for (int i = 0; i < (int)HRTIM_STU_NUMOF; i++)
    {
        if (list_tu[i] == tu)
        {
            return i;
        }
    }
    return -1;
}

/* Period event ISR of a slave timing unit; arg is its index in list_tu */
static void _hrtim_tu_callback(const void *arg)
{
    int i = (int)(uintptr_t)arg;

    LL_HRTIM_ClearFlag_REP(HRTIM1, list_tu[i]);

    if (tu_callback[i] != NULL)
    {
        tu_callback[i]();
    }
}

/* IRQ line of each slave timing unit, in list_tu order */
static const uint8_t HRTIM_TU_IRQ_NUMBER[HRTIM_STU_NUMOF] =
#if defined(CONFIG_SOC_SERIES_STM32G4X)
    {68, 69, 70, 71, 72, 74};
#else
    {68, 69, 70, 71, 72};
#endif

/* Connect the slave timing unit ISRs once (IRQ_CONNECT needs constants) */
static void _hrtim_tu_irq_connect(void)
{
    static bool connected = false;

    if (connected)
    {
        return;
    }
    IRQ_CONNECT(68, HRTIM_IRQ_PRIO, _hrtim_tu_callback, (void *)0, HRTIM_IRQ_FLAGS);
    IRQ_CONNECT(69, HRTIM_IRQ_PRIO, _hrtim_tu_callback, (void *)1, HRTIM_IRQ_FLAGS);
    IRQ_CONNECT(70, HRTIM_IRQ_PRIO, _hrtim_tu_callback, (void *)2, HRTIM_IRQ_FLAGS);
    IRQ_CONNECT(71, HRTIM_IRQ_PRIO, _hrtim_tu_callback, (void *)3, HRTIM_IRQ_FLAGS);
    IRQ_CONNECT(72, HRTIM_IRQ_PRIO, _hrtim_tu_callback, (void *)4, HRTIM_IRQ_FLAGS);
#if defined(CONFIG_SOC_SERIES_STM32G4X)
    IRQ_CONNECT(74, HRTIM_IRQ_PRIO, _hrtim_tu_callback, (void *)5, HRTIM_IRQ_FLAGS);
#endif
    connected = true;
}

void hrtim_PeriodicEvent_configure(hrtim_tu_t tu, uint32_t repetition,
                                   hrtim_callback_t callback)
{
    /* Memorize user callback: the master's (critical task) and each
       slave timing unit's are kept apart */
    int i = _tu_index(tu);
    if (i < 0)
    {
        user_callback = callback;
    }
    else
    {
        tu_callback[i] = callback;
    }

    /* Set repetition counter to repetition-1 so that an event
     * is triggered every "repetition" number of periods.
     */
    LL_HRTIM_TIM_SetRepetition(HRTIM1, tu, repetition - 1);
}

/* Master period event: a zero-latency interrupt must be connected with
 * IRQ_DIRECT_CONNECT (Zephyr asserts it), and must never ask the kernel to
 * reschedule (returns 0). */
ISR_DIRECT_DECLARE(_hrtim_master_isr)
{
    _hrtim_callback();
    return 0;
}

void hrtim_PeriodicEvent_en(hrtim_tu_t tu)
{
    int i = _tu_index(tu);
    if (i >= 0)
    {
        /* Slave timing unit: its own IRQ line, the master's is untouched */
        _hrtim_tu_irq_connect();
        LL_HRTIM_ClearFlag_REP(HRTIM1, tu);
        LL_HRTIM_EnableIT_REP(HRTIM1, tu);
        irq_enable(HRTIM_TU_IRQ_NUMBER[i]);
        return;
    }

    if (LL_HRTIM_GetSyncInSrc(HRTIM1) == LL_HRTIM_SYNCIN_SRC_NONE)
    {
        /* Enabling the interrupt on repetition counter event*/
        LL_HRTIM_EnableIT_REP(HRTIM1, tu);
    }

    if (LL_HRTIM_GetSyncInSrc(HRTIM1) == LL_HRTIM_SYNCIN_SRC_EXTERNAL_EVENT)
    {
        /* Enabling interruption on synch pulse
        in case of slave communication mode*/
        LL_HRTIM_EnableIT_SYNC(HRTIM1);
    }

    /* The master's period event runs the critical task: a zero-latency
     * interrupt, as with source_tim6, so that no kernel critical section
     * delays its start (up to 30 us at 50 us with Zephyr 4.4.2,
     * Core-staging#127). The slave units' period events (spin.pwm user
     * callbacks, which may call the kernel) stay kernel interrupts. */
    IRQ_DIRECT_CONNECT(HRTIM_IRQ_NUMBER,
                       HRTIM_IRQ_PRIO,
                       _hrtim_master_isr,
                       IRQ_ZERO_LATENCY);

    irq_enable(HRTIM_IRQ_NUMBER);
}

void hrtim_PeriodicEvent_dis(hrtim_tu_t tu)
{
    int i = _tu_index(tu);
    if (i >= 0)
    {
        /* Slave timing unit: leave the master's IRQ (critical task) on */
        LL_HRTIM_DisableIT_REP(HRTIM1, tu);
        irq_disable(HRTIM_TU_IRQ_NUMBER[i]);
        return;
    }

    irq_disable(HRTIM_IRQ_NUMBER);
    /* Disabling the interrupt on repetition counter event */
    LL_HRTIM_DisableIT_REP(HRTIM1, tu);
}

void hrtim_PeriodicEvent_SetRep(hrtim_tu_t tu, uint32_t repetition)
{
    /* Set repetition counter to repetition-1 so that an event
     * is triggered every "repetition" number of periods.
     */
    LL_HRTIM_TIM_SetRepetition(HRTIM1, tu, repetition - 1);
}

uint32_t hrtim_PeriodicEvent_GetRep(hrtim_tu_t tu)
{
    return LL_HRTIM_TIM_GetRepetition(HRTIM1, tu) + 1;
}

void DualDAC_init(hrtim_tu_number_t tu_number)
{
    LL_HRTIM_TIM_SetDualDacResetTrigger(HRTIM1,
                                        tu_channel[tu_number]->pwm_conf.pwm_tu,
                                        LL_HRTIM_DCDR_COUNTER);

    LL_HRTIM_TIM_SetDualDacStepTrigger(HRTIM1,
                                       tu_channel[tu_number]->pwm_conf.pwm_tu,
                                       LL_HRTIM_DCDS_CMP2);

    LL_HRTIM_TIM_EnableDualDacTrigger(HRTIM1,
                                      tu_channel[tu_number]->pwm_conf.pwm_tu);
}

static hrtim_frequency_hook_t frequency_hook = NULL;

void hrtim_frequency_hook_set(hrtim_frequency_hook_t hook)
{
    frequency_hook = hook;
}

uint64_t hrtim_master_clock_hz(void)
{
    #if defined(CONFIG_SOC_SERIES_STM32F3X)
        uint64_t f_hrtim = (uint64_t)hrtim_get_apb2_clock() * 2U;
    #else
        uint64_t f_hrtim = (uint64_t)hrtim_get_apb2_clock();
    #endif
    return (f_hrtim * 32U) >> timerMaster.pwm_conf.ckpsc;
}

uint32_t hrtim_master_period_for_frequency(uint32_t frequency)
{
    if (frequency == 0U)
    {
        return 0U;
    }
    /* Rounded to the nearest count: the remainder used to be dropped, up to
     * 31 counts (300 kHz ran at 300.35 kHz, Core-staging#178). */
    return (uint32_t)((hrtim_master_clock_hz() + frequency / 2U) / frequency);
}

int8_t hrtim_change_frequency(uint32_t new_frequency)
{
    if ( (new_frequency == 0U) ||
         (new_frequency < timerMaster.pwm_conf.min_frequency) )
    {
        if (!k_is_in_isr())
        {
            printk("setFrequency(%u Hz): below the minimum frequency, %u Hz\n",
                   (unsigned)new_frequency,
                   (unsigned)timerMaster.pwm_conf.min_frequency);
        }
        return HRTIM_FREQUENCY_BELOW_MIN;
    }

    /* Current mode keeps its sawtooth, slope compensation and CMP1 at the
     * old period: refused until Core-staging#177. */
    for (uint8_t channel = PWMA; channel <= PWMF; channel++)
    {
        if ( (tu_channel[channel]->pwm_conf.unit_on == UNIT_ON) &&
             (tu_channel[channel]->pwm_conf.pwm_mode == CURRENT_MODE) )
        {
            if (!k_is_in_isr())
            {
                printk("setFrequency(%u Hz): refused in current mode (Core-staging#177)\n",
                       (unsigned)new_frequency);
            }
            return HRTIM_FREQUENCY_CURRENT_MODE;
        }
    }

    uint32_t new_master_period = hrtim_master_period_for_frequency(new_frequency);

    /* The critical task's check comes before any write: a refused change
     * changes nothing (ADR 0019). */
    uint32_t repetition = 0U;
    if (frequency_hook != NULL)
    {
        int8_t rc = frequency_hook(new_master_period, &repetition);
        if (rc != HRTIM_FREQUENCY_OK)
        {
            return rc;
        }
    }

    /* With the critical task on the master's repetition event, the master
     * takes its new period, repetition and compares only at that event, and
     * the timing units at their next period. For this one change, the units
     * take their update from the master's, so that everything switches at the
     * task's next period. Updates are suspended while the registers are
     * written, so that an event in the middle transfers nothing. */
    bool at_task_period = (repetition != 0U) &&
                          LL_HRTIM_IsEnabledIT_REP(HRTIM1, LL_HRTIM_TIMER_MASTER);
    bool deferred = (at_task_period == false) && deferred_mode;
    if (at_task_period)
    {
        LL_HRTIM_SuspendUpdate(HRTIM1, LL_HRTIM_TIMER_ALL);
        if (!frequency_switch_pending)
        {
            _hrtim_units_on_master_update();
        }
    }
    else if (deferred)
    {
        /* Stays suspended until the TIM6 interrupt releases it. A change
         * released but not yet transferred is suspended again: the units are
         * still on the master's update. */
        LL_HRTIM_SuspendUpdate(HRTIM1, LL_HRTIM_TIMER_ALL);
        if (deferred_state == DEFERRED_NONE)
        {
            _hrtim_units_on_master_update();
        }
    }

    {
        float32_t duty_cycle_ratio;
        float32_t phase_shift_ratio;

        int16_t  new_shift;
        uint16_t new_duty;
        uint16_t new_tu_period;

        int16_t  old_shift;
        uint16_t old_duty;
        uint16_t old_period;

        hrtim_tu_t timing_unit;

            timerMaster.pwm_conf.frequency = new_frequency;

            if (repetition != 0U)
            {
                LL_HRTIM_TIM_SetRepetition(HRTIM1, MSTR, repetition - 1U);
            }

    
            LL_HRTIM_TIM_SetPeriod(HRTIM1, MSTR, new_master_period);
            
            timerMaster.pwm_conf.period = new_master_period;

            for(uint8_t channel = PWMA; channel<=PWMF; channel++){
                timing_unit = tu_channel[channel]->pwm_conf.pwm_tu;                
                old_duty = tu_channel[channel]->pwm_conf.duty_cycle;
                old_period = tu_channel[channel]->pwm_conf.period;
                old_shift = tu_channel[channel]->phase_shift.value;
                
                if(tu_channel[channel]->pwm_conf.modulation==UpDwn){
                    new_tu_period = new_master_period/2;
                }else{
                    new_tu_period = new_master_period;
                }

                duty_cycle_ratio = (float32_t)old_duty/(float32_t)old_period;               

                new_duty = duty_cycle_ratio*new_tu_period;

                LL_HRTIM_TIM_SetPeriod(HRTIM1,timing_unit,new_tu_period);

                /* The ADC trigger point (CMP3) keeps its place in the
                 * period, within the compare limits (ADR 0019). */
                uint32_t old_trigger = HRTIM1->sTimerxRegs[channel].CMP3xR;
                if ( (old_trigger != 0U) && (old_period != 0U) )
                {
                    uint32_t new_trigger = (uint32_t)(((uint64_t)old_trigger * new_tu_period
                                                       + old_period / 2U) / old_period);
                    uint32_t low = tu_channel[channel]->pwm_conf.duty_min;
                    if (new_trigger < low)
                    {
                        new_trigger = low;
                    }
                    if (new_trigger >= new_tu_period)
                    {
                        new_trigger = new_tu_period - 1U;
                    }
                    HRTIM1->sTimerxRegs[channel].CMP3xR = new_trigger;
                }

                phase_shift_ratio = (float32_t)old_shift/(float32_t)old_period;
                new_shift = phase_shift_ratio*new_tu_period;
                
                tu_channel[channel]->pwm_conf.frequency = new_frequency;
                hrtim_phase_shift_set(channel, new_shift);

                tu_channel[channel]->phase_shift.value = new_shift;
                tu_channel[channel]->pwm_conf.period = new_tu_period;
                /* Rescaling can move a valid pulse below the hardware limit.
                 * Keep endpoints and hardware bounds on the common path. */
                /* The duty limits follow the period, for spin.pwm as for
                 * shield.power (ADR 0019). */
                tu_channel[channel]->pwm_conf.duty_min_user =
                    tu_channel[channel]->pwm_conf.duty_min_user_float * new_tu_period;
                tu_channel[channel]->pwm_conf.duty_max_user =
                    tu_channel[channel]->pwm_conf.duty_max_user_float * new_tu_period;
                hrtim_duty_cycle_set(channel,
                    tu_channel[channel]->pwm_conf.duty_swap ? new_tu_period : new_duty);
            }
    }

    if (at_task_period)
    {
        frequency_switch_pending = true;
        LL_HRTIM_ResumeUpdate(HRTIM1, LL_HRTIM_TIMER_ALL);
    }
    else if (deferred)
    {
        deferred_state = DEFERRED_WRITTEN;
    }

    return HRTIM_FREQUENCY_OK;
}

void hrtim_output_hot_swap(hrtim_tu_number_t tu_number){
    
    hrtim_switch_convention_t convention = tu_channel[tu_number]->switch_conv.convention;
    uint8_t current_swap_state = tu_channel[tu_number]->pwm_conf.duty_swap;

    if(current_swap_state == false){
        if(convention == conv_PWMx1){
            LL_HRTIM_EnableSwapOutputs(HRTIM1, tu_channel[tu_number]->pwm_conf.pwm_tu);
            tu_channel[tu_number]->pwm_conf.duty_swap = 1;    
        }
        else
        {
            LL_HRTIM_DisableSwapOutputs(HRTIM1, tu_channel[tu_number]->pwm_conf.pwm_tu);
            tu_channel[tu_number]->pwm_conf.duty_swap = 1;        
        }
    }else{
        if(convention == conv_PWMx1){
            LL_HRTIM_DisableSwapOutputs(HRTIM1, tu_channel[tu_number]->pwm_conf.pwm_tu);
            tu_channel[tu_number]->pwm_conf.duty_swap = 0;    
        }
        else
        {
            LL_HRTIM_EnableSwapOutputs(HRTIM1, tu_channel[tu_number]->pwm_conf.pwm_tu);
            tu_channel[tu_number]->pwm_conf.duty_swap = 0;        
        }
    }
}

uint32_t hrtim_get_resolution_ps(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.resolution;
}

uint16_t hrtim_get_max_period(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.max_period;
}

uint16_t hrtim_get_min_period(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.min_period;
}

uint32_t hrtim_get_max_frequency(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.max_frequency;
}

uint32_t hrtim_get_min_frequency(hrtim_tu_number_t tu_number)
{
    return tu_channel[tu_number]->pwm_conf.min_frequency;
}
