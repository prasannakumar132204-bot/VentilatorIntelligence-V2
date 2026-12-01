"""Explainable cause differentiation for V2 VentilatorIntelligence.

Generates possible-cause explanations based on observed parameter patterns.
Every result lists observed evidence, affected parameters, persistence time,
possible and alternative explanations, limitations and verification steps.

All explanations are labeled as POSSIBLE CAUSES, never confirmed faults or diagnoses.
"""

from __future__ import annotations

from typing import Any, List

from ..parameters import PARAMETERS


def differentiate(mode: str, param_status: dict[str, dict],
                  persistence_s: float, source: str, is_synthetic: bool,
                  n_base: int) -> dict[str, Any]:
    """Produce an explainable differentiation result from the current param status.

    ``source`` is "hardware" or "openvent". It decides which explanations are
    relevant; emulator data is simulation-derived and must not be described as
    a physical pressure/flow measurement.

    Returns a dict with:
    - cause_status: one of "Cause undetermined", or a descriptive cause label
    - summary: one-sentence summary of the evidence
    - observed_evidence: list of observed evidence strings
    - affected_parameters: list of affected parameter keys
    - possible_explanations: list of possible cause labels (POSSIBLE CAUSES)
    - alternative_explanations: list of alternative cause labels
    - recommended_verification_steps: list of verification step strings
    - limitations: list of limitation strings
    - confirmed: always False (this is experimental, not clinical)
    """
    
    affected_keys = [k for k, s in param_status.items()
                     if s.get("persistent") and k in PARAMETERS]
    affected_labels = [PARAMETERS[k].label for k in affected_keys]
    
    observed_evidence: List[str] = []
    possible_explanations: List[str] = []
    alternative_explanations: List[str] = []
    recommended_verification_steps: List[str] = []
    limitations: List[str] = []
    
    # Build observed evidence from persistent parameters
    for key in affected_keys:
        ps = param_status.get(key, {})
        direction = ps.get("direction") or "?"
        deviation = ps.get("deviation") or 0
        onset = ps.get("onset_ts")
        if onset is not None:
            observed_evidence.append(
                f"{PARAMETERS[key].label} {direction} {abs(deviation):.1f} {PARAMETERS[key].unit} "
                f"since onset ({persistence_s:.0f}s ago)"
            )
    
    if not affected_keys:
        observed_evidence.append("No parameters currently persistently abnormal")
    
    # Determine cause based on pattern
    mode_upper = mode.upper()
    
    # Single parameter persistent
    if len(affected_keys) == 1:
        key = affected_keys[0]
        direction = param_status.get(key, {}).get("direction") or "?"

        if key in ["hx710b_raw", "pressure_cmh2o"] and source == "hardware":
            # Hardware pressure change
            if direction == "up":
                possible_explanations.append(
                    "Increased pressure in the test setup or restricted pneumatic path"
                )
                alternative_explanations.append(
                    "Sensor drift or electrical noise affecting raw count"
                )
                recommended_verification_steps.append(
                    "Inspect tubing and pneumatic connections; check sensor input conditions"
                )
                limitations.append(
                    "HX710B raw counts are uncalibrated; calibrated pressure requires reference measurement"
                )
            else:
                possible_explanations.append(
                    "Decreased pressure in the test setup or opened pneumatic path"
                )
                alternative_explanations.append(
                    "Sensor reference change or baseline shift"
                )
                recommended_verification_steps.append(
                    "Check for leaks in the system; verify sensor reference voltage"
                )
                limitations.append(
                    "HX710B raw counts are uncalibrated; calibrated pressure requires reference measurement"
                )
        
        elif key in ["peak_inspiratory_pressure", "plateau_pressure", "peep"] and source == "openvent":
            # OpenVentSim pressure change
            if direction == "up":
                possible_explanations.append(
                    "Possible change in simulated pressure settings"
                )
                alternative_explanations.append(
                    "Change in simulator conditions or mode configuration"
                )
                recommended_verification_steps.append(
                    "Verify emulator parameter settings match expected configuration"
                )
                limitations.append(
                    "Emulator values are simulated, not clinically measured"
                )
            else:
                possible_explanations.append(
                    "Possible decrease in simulated pressure or emulator parameter change"
                )
                alternative_explanations.append(
                    "Change in simulator conditions or expiratory settings"
                )
                recommended_verification_steps.append(
                    "Check emulator PEEP and pressure settings; verify simulated expiratory condition"
                )
                limitations.append(
                    "Emulator values are simulated, not clinically measured"
                )
        
        elif key == "tidal_volume":
            if direction == "up":
                possible_explanations.append(
                    "Increased tidal volume from simulator or changed lung compliance"
                )
                alternative_explanations.append(
                    "Change in inspired volume setting or leak adjustment"
                )
                recommended_verification_steps.append(
                    "Inspect for simulated leaks; verify volume regulation"
                )
                limitations.append(
                    "Tidal volume from emulator is snapshot, not breath-averaged"
                )
            else:
                possible_explanations.append(
                    "Decreased tidal volume from simulator or changed lung compliance"
                )
                alternative_explanations.append(
                    "Change in expiratory volume setting or increased resistance"
                )
                recommended_verification_steps.append(
                    "Check emulator volume settings; verify simulated lung mechanics"
                )
                limitations.append(
                    "Emulator values are simulated, not clinically measured"
                )
        
        elif key == "respiration_rate":
            if direction == "up":
                possible_explanations.append(
                    "Increased respiratory rate from simulator settings"
                )
                alternative_explanations.append(
                    "Change in mode or trigger sensitivity"
                )
                recommended_verification_steps.append(
                    "Verify emulator respiratory rate settings; check for mode mismatch"
                )
                limitations.append(
                    "Emulator respiratory rate is calculated, not directly measured"
                )
            else:
                possible_explanations.append(
                    "Decreased respiratory rate from simulator settings"
                )
                alternative_explanations.append(
                    "Change in apnea period or expiratory time"
                )
                recommended_verification_steps.append(
                    "Check emulator apnea and expiratory time settings"
                )
                limitations.append(
                    "Emulator respiratory rate is calculated, not directly measured"
                )
        
        else:
            # Generic single parameter change
            possible_explanations.append(
                f"Single parameter change observed: {PARAMETERS[key].label} {direction}"
            )
            alternative_explanations.append(
                f"Measurement variation or transient fluctuation in {PARAMETERS[key].label}"
            )
            recommended_verification_steps.append(
                "Compare with known reference; inspect sensor and connection conditions"
            )
            limitations.append(
                "Single parameter change may be within normal experimental variation"
            )
    
    # Two or more related parameters persistent
    elif len(affected_keys) >= 2:
        # Check if they're in the same group
        groups = set()
        for key in affected_keys:
            if key in PARAMETERS:
                groups.add(PARAMETERS[key].group)
        
        if len(groups) == 1:
            # Parameters in same group - mechanics-based explanation
            group = groups.pop()
            if group == "pressure":
                possible_explanations.append(
                    "Related pressure parameters persistently abnormal - possible change in "
                    "ventilator settings or simulated lung mechanics"
                )
                alternative_explanations.append(
                    "Systematic measurement offset or calibration drift affecting multiple parameters"
                )
                recommended_verification_steps.append(
                    "Inspect tubing and pneumatic connections; verify sensor calibration"
                )
                limitations.append(
                    "Multiple related parameters may reflect common cause or systematic offset"
                )
            elif group == "volume":
                possible_explanations.append(
                    "Related volume parameters persistently abnormal - possible change in "
                    "lung compliance or simulator settings"
                )
                alternative_explanations.append(
                    "Leak adjustment or volume regulation change affecting multiple parameters"
                )
                recommended_verification_steps.append(
                    "Check for simulated leaks; verify volume regulation settings"
                )
                limitations.append(
                    "Volume parameters may be affected by leak fraction and measurement timing"
                )
            elif group == "rate":
                possible_explanations.append(
                    "Related rate parameters persistently abnormal - possible change in "
                    "respiratory settings or mode configuration"
                )
                alternative_explanations.append(
                    "Measurement timing or mode transition affecting multiple rate parameters"
                )
                recommended_verification_steps.append(
                    "Verify emulator respiratory settings; check mode configuration"
                )
                limitations.append(
                    "Rate parameters may be affected by mode transitions and measurement windows"
                )
            else:
                possible_explanations.append(
                    f"Related parameters from {group} group persistently abnormal"
                )
                recommended_verification_steps.append(
                    "Inspect related system components and configuration settings"
                )
                limitations.append(
                    "Same-group parameters may share common cause or measurement dependency"
                )
        else:
            # Parameters from different groups - possible systematic issue
            possible_explanations.append(
                "Multiple parameters from different groups persistently abnormal - "
                "possible systematic issue or configuration change"
            )
            alternative_explanations.append(
                "Common environmental factor affecting multiple measurement systems"
            )
            recommended_verification_steps.append(
                "Check power supply, grounding, and environmental conditions; "
                "verify all sensor and emulator configurations"
            )
            limitations.append(
                "Cross-group abnormalities may indicate systemic issue or measurement interaction"
            )
        
        # Add summary based on persistence time
        if persistence_s >= 40:
            observed_evidence.append(
                f"≥2 related parameters abnormal for {persistence_s:.0f}s - sustained episode"
            )
        elif persistence_s >= 20:
            observed_evidence.append(
                f"≥2 related parameters abnormal for {persistence_s:.0f}s - persistent trend"
            )
    
    # No persistent parameters but some flagged
    else:
        flagged = sorted(affected_keys)
        observed_evidence.append(
            f"Isolated deviations in: {', '.join(PARAMETERS[k].label for k in flagged)}"
        )
        possible_explanations.append(
            "Isolated/non-persistent deviations observed - likely transient fluctuation"
        )
        alternative_explanations.append(
            "Transient noise or temporary condition within normal experimental variation"
        )
        recommended_verification_steps.append(
            "Wait for persistence; compare with known reference; inspect for temporary conditions"
        )
        limitations.append(
            "Non-persistent flags may resolve on their own without intervention"
        )
    
    # Add summary
    summary = "Cause undetermined"
    if possible_explanations:
        summary = possible_explanations[0]
    elif observed_evidence:
        summary = observed_evidence[0]
    
    # If we have very few explanations and no clear pattern
    if not possible_explanations and not alternative_explanations and observed_evidence:
        summary = f"Observed: {observed_evidence[0]}"
    
    return {
        "cause_status": summary,
        "summary": summary,
        "observed_evidence": observed_evidence,
        "affected_parameters": affected_labels,
        "possible_explanations": possible_explanations,
        "alternative_explanations": alternative_explanations,
        "recommended_verification_steps": recommended_verification_steps,
        "limitations": limitations,
        "confirmed": False,
    }