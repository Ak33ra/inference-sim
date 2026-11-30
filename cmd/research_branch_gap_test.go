package cmd

import "testing"

func TestBranchGapRejectsConflictingModes(t *testing.T) {
	oldManifest, oldInput, oldThreshold, oldPriority, oldDecisions := researchBranchGapManifest, semiClosedInput, researchBranchGapThresholdUs, researchBranchGapPriority, researchBranchGapDecisions
	oldScheduler, oldPreemption, oldMode, oldRouter, oldCAAS := scheduler, preemptionPolicy, researchSchedulerMode, researchRouter, researchCAAS
	t.Cleanup(func() {
		researchBranchGapManifest, semiClosedInput, researchBranchGapThresholdUs, researchBranchGapPriority, researchBranchGapDecisions = oldManifest, oldInput, oldThreshold, oldPriority, oldDecisions
		scheduler, preemptionPolicy, researchSchedulerMode, researchRouter, researchCAAS = oldScheduler, oldPreemption, oldMode, oldRouter, oldCAAS
	})
	researchBranchGapManifest = "shape.json"
	semiClosedInput = "input"
	researchBranchGapThresholdUs = 20_000_000
	researchBranchGapPriority = false
	researchBranchGapDecisions = ""
	scheduler, preemptionPolicy, researchSchedulerMode, researchRouter = "fcfs", "fcfs", "", ""
	researchCAAS = false
	if err := validateBranchGapFlags(); err != nil {
		t.Fatal(err)
	}
	researchCAAS = true
	if validateBranchGapFlags() == nil {
		t.Fatal("allowed CAAS conflict")
	}
	researchCAAS = false
	scheduler = "sjf"
	if validateBranchGapFlags() == nil {
		t.Fatal("allowed non-FCFS scheduler")
	}
	scheduler = "fcfs"
	researchBranchGapThresholdUs = -1
	if validateBranchGapFlags() == nil {
		t.Fatal("allowed negative threshold")
	}
	researchBranchGapThresholdUs = 20_000_000
	researchBranchGapManifest = ""
	researchBranchGapPriority = true
	if validateBranchGapFlags() == nil {
		t.Fatal("allowed priority without manifest")
	}
}
