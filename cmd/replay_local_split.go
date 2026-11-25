package cmd

import (
	"fmt"

	"github.com/spf13/cobra"
)

var localSplitServiceManifest, localSplitDecisions string

func registerLocalSplitFlags(c *cobra.Command) {
	c.Flags().StringVar(&localSplitServiceManifest, "research-local-split-service-manifest", "", "Research: seven llm-d-routed native SPF queues and one largest-first work stealer, using a calibrated request service manifest")
	c.Flags().StringVar(&localSplitDecisions, "research-local-split-decisions", "", "Write native local SPLIT routing, readiness, admission and steal decisions as JSON")
}

func validateLocalSplitFlags() error {
	if localSplitServiceManifest == "" {
		if localSplitDecisions != "" {
			return fmt.Errorf("--research-local-split-decisions requires --research-local-split-service-manifest")
		}
		return nil
	}
	if semiClosedInput == "" || researchRouter != "" || researchSchedulerMode != "" {
		return fmt.Errorf("local request-split requires semi-closed replay with the stock llm-d router and no other research scheduler")
	}
	return nil
}
