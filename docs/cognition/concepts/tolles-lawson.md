# Tolles-Lawson Model

> **Type:** concept
> **Category:** —
> **Added:** 2026-04-20
> **Tags:** magnetic compensation, aeromagnetic

---

## Definition

The Tolles-Lawson model is a linear model for aircraft magnetic compensation in aeromagnetic surveying. It decomposes the aircraft's magnetic interference into permanent, induced, and eddy-current components and expresses each as a linear combination of direction cosines of the geomagnetic field relative to the aircraft body axes.

The model represents the total interference field as:

$$B_{tl} = \sum_{i=1}^{3} c_i \hat{u}_i + \sum_{i=1}^{3}\sum_{j=1}^{3} c_{ij} \hat{u}_i \hat{u}_j + \sum_{i=1}^{3}\sum_{j=1}^{3} c'_{ij} \hat{u}_i \dot{\hat{u}}_j$$

where $\hat{u}_i$ are direction cosines and $c$, $c_{ij}$, $c'_{ij}$ are calibration coefficients fit by least-squares regression.

## Codebase Connections

_No codebase connections found._

## Key Papers

- _No papers ingested yet._

## Related Concepts

- _No related concepts ingested yet._

## Open Questions

- How sensitive are the fitted coefficients to flight maneuver design?
- Does the eddy-current term remain stable across different aircraft?
