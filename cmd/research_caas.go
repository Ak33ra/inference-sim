package cmd

import (
	"fmt"
	"path/filepath"

	"github.com/inference-sim/inference-sim/sim"
)

var researchCAAS bool
var researchCAASDecisions string
var researchCAASReport *sim.CAASReport

func validateCAASFlags() error {
	if !researchCAAS {
		if researchCAASDecisions != "" {
			return fmt.Errorf("--research-caas-decisions requires --research-caas")
		}
		return nil
	}
	if semiClosedInput == "" {
		return fmt.Errorf("--research-caas requires semi-closed replay")
	}
	if prefillInstances > 0 || decodeInstances > 0 || prefillDecodeInstances > 0 || encodeInstances > 0 {
		return fmt.Errorf("--research-caas requires colocated engines")
	}
	if scheduler != "fcfs" || preemptionPolicy != "fcfs" || researchSchedulerMode != "" || researchRouter != "" || requestSJFManifest != "" || cacheAwareSPF || localSplitServiceManifest != "" || semiClosedCausalTierThresholds != "" {
		return fmt.Errorf("--research-caas requires stock routing and native FCFS without other study modes")
	}
	if researchCAASDecisions != "" {
		out, err := filepath.Abs(researchCAASDecisions)
		if err != nil {
			return err
		}
		for _, path := range []string{semiClosedInput, semiClosedReport, replayMetricsPath, resultsPath, filepath.Join(semiClosedInput, "manifest.json"), filepath.Join(semiClosedInput, "corpus.jsonl"), filepath.Join(semiClosedInput, "audit.jsonl")} {
			if path == "" {
				continue
			}
			abs, err := filepath.Abs(path)
			if err != nil {
				return err
			}
			if sameSemiClosedFile(out, abs) {
				return fmt.Errorf("--research-caas-decisions must be separate from inputs and results")
			}
		}
	}
	return nil
}
