package cmd

import (
	"fmt"
	"path/filepath"

	"github.com/inference-sim/inference-sim/sim"
)

var researchBranchGapManifest string
var researchBranchGapThresholdUs int64
var researchBranchGapPriority bool
var researchBranchGapDecisions string
var researchBranchGapConfig *sim.BranchGapConfig

func validateBranchGapFlags() error {
	if researchBranchGapManifest == "" {
		if researchBranchGapPriority || researchBranchGapDecisions != "" {
			return fmt.Errorf("branch gap priority and decisions require --research-branch-gap-manifest")
		}
		return nil
	}
	if semiClosedInput == "" || prefillInstances > 0 || decodeInstances > 0 || prefillDecodeInstances > 0 || encodeInstances > 0 {
		return fmt.Errorf("branch gap requires colocated semi-closed replay")
	}
	if researchBranchGapThresholdUs < 0 {
		return fmt.Errorf("branch gap threshold must be nonnegative")
	}
	if scheduler != "fcfs" || preemptionPolicy != "fcfs" || researchCAAS || researchSchedulerMode != "" || researchRouter != "" || requestSJFManifest != "" || cacheAwareSPF || localSplitServiceManifest != "" || semiClosedCausalTierThresholds != "" {
		return fmt.Errorf("branch gap requires stock routing and native FCFS without other study modes")
	}
	if researchBranchGapDecisions != "" {
		out, err := filepath.Abs(researchBranchGapDecisions)
		if err != nil {
			return err
		}
		for _, path := range []string{researchBranchGapManifest, semiClosedInput, semiClosedReport, replayMetricsPath, resultsPath, filepath.Join(semiClosedInput, "manifest.json"), filepath.Join(semiClosedInput, "corpus.jsonl"), filepath.Join(semiClosedInput, "audit.jsonl")} {
			if path == "" {
				continue
			}
			abs, err := filepath.Abs(path)
			if err != nil {
				return err
			}
			if sameSemiClosedFile(out, abs) {
				return fmt.Errorf("branch gap decisions must be separate from inputs and results")
			}
		}
	}
	return nil
}
