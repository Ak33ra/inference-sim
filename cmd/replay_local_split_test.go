package cmd

import "testing"

func TestLocalSplitFlagContract(t *testing.T) {
	oldManifest, oldDecisions, oldInput, oldRouter, oldScheduler := localSplitServiceManifest, localSplitDecisions, semiClosedInput, researchRouter, researchSchedulerMode
	t.Cleanup(func() {
		localSplitServiceManifest, localSplitDecisions, semiClosedInput, researchRouter, researchSchedulerMode = oldManifest, oldDecisions, oldInput, oldRouter, oldScheduler
	})
	for _, tc := range []struct {
		manifest, decisions, input, router, scheduler string
		valid                                         bool
	}{
		{valid: true},
		{decisions: "decisions.json"},
		{manifest: "service.json"},
		{manifest: "service.json", input: "dag.jsonl", valid: true},
		{manifest: "service.json", input: "dag.jsonl", router: "request-split"},
		{manifest: "service.json", input: "dag.jsonl", scheduler: "atlas"},
	} {
		localSplitServiceManifest, localSplitDecisions, semiClosedInput, researchRouter, researchSchedulerMode = tc.manifest, tc.decisions, tc.input, tc.router, tc.scheduler
		if err := validateLocalSplitFlags(); (err == nil) != tc.valid {
			t.Fatalf("%+v: %v", tc, err)
		}
	}
}
