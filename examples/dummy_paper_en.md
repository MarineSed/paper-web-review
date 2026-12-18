# Thermal Cooling Dynamics of Pour-Over Coffee: A Synthetic Benchmark

*A. Barista, B. Physicist — Open Demo Lab, 2026*

## Highlights

- Demonstrates offline bilingual HTML5 rendering with native MathML equations.
- Supports inline editing, Track Changes diff, and categorized review annotations.
- Embeds local figures as Base64 data URIs for zero-dependency single-file sharing.

## Abstract

We construct a synthetic cooling experiment comparing beverage temperature evolution in an open ceramic mug versus a vacuum-insulated flask under controlled room temperature $T_{\mathrm{env}} = 22^\circ\mathrm{C}$. Across $N = 30$ synthetic trials, the exponential cooling constant $k$ cleanly separates radiative–convective heat loss from insulated thermal retention.

**Keywords:** synthetic benchmark; Newton cooling law; thermal retention; interactive review

## 1. Introduction

Freshly brewed pour-over coffee typically exits the dripper near $T_0 = 92^\circ\mathrm{C}$, well above the comfortable drinking window of $55\text{--}65^\circ\mathrm{C}$. Predicting how quickly a beverage cools depends on vessel geometry, lid coverage, and ambient airflow.

## 2. Cooling Model

Under Newton's law of cooling with an effective heat-transfer constant $k$, the beverage temperature $T(t)$ at elapsed time $t$ satisfies:

$$
T(t) = T_{\mathrm{env}} + \left(T_0 - T_{\mathrm{env}}\right)\exp(-k t) \tag{1}
$$

![Fig. 1. Synthetic comparison of temperature decay in a vacuum-insulated flask (dashed amber) versus an open ceramic mug (solid blue) over elapsed time $t$.](dummy_fig.svg)

**Table 1.** Summary of synthetic vessel benchmark scenarios.

| Vessel Type | Cooling Constant $k$ ($\mathrm{min^{-1}}$) | Temperature at 20 min ($^\circ\mathrm{C}$) | Retention Class |
| :--- | :---: | :---: | :---: |
| Vacuum flask | $0.008$ | $81.6 \pm 0.5$ | High |
| Lidded paper cup | $0.024$ | $65.3 \pm 0.8$ | Moderate |
| Open ceramic mug | $0.052$ | $46.7 \pm 1.1$ | Fast cooling |

*Note:* Values represent synthetic benchmark means and standard deviations.

## 3. Conclusions

This synthetic manuscript validates every component of the offline interactive review workbench, including equations, tables, Base64-embedded figures, bilingual alignment, and JSON/Markdown revision exports.

## References

- Newton, I. (1701). Scala graduum caloris. *Philosophical Transactions of the Royal Society*, 22, 824–829.
- Incropera, F. P., & DeWitt, D. P. (2002). *Fundamentals of Heat and Mass Transfer*. Wiley.
