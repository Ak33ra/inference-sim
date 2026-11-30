package cmd

import (
	"bytes"
	"encoding/json"
	"github.com/spf13/cobra"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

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

func TestBranchGapCLIEnablesOracleBeforeStart(t *testing.T) {
	saved := captureCmdLevelVars()
	t.Cleanup(saved.restore)
	restoreSemiClosedFlags(t)
	oldManifest, oldDecisions, oldConfig := researchBranchGapManifest, researchBranchGapDecisions, researchBranchGapConfig
	t.Cleanup(func() {
		researchBranchGapManifest, researchBranchGapDecisions, researchBranchGapConfig = oldManifest, oldDecisions, oldConfig
	})
	catalog := setupKernelTestFixtures(t)
	deployment := newKernelDeployment(t, 42, nil)
	dir := t.TempDir()
	dag := `{"id":"f","models":["MODEL"],"block_size":64,"hash_id_scope":"local","requests":[{"req_id":0,"parent_ids":[],"type":"n","t":0,"api_time":1,"model":"MODEL","in":64,"out":1,"hash_ids":[0]},{"type":"subagent","agent_id":"a","requests":[{"req_id":1,"parent_ids":[0],"type":"n","t":1,"api_time":1,"model":"MODEL","in":64,"out":1,"hash_ids":[0]}]},{"type":"subagent","agent_id":"b","requests":[{"req_id":2,"parent_ids":[0],"type":"n","t":1,"api_time":1,"model":"MODEL","in":64,"out":1,"hash_ids":[0]}]},{"req_id":3,"parent_ids":[1,2],"type":"n","t":2,"api_time":1,"model":"MODEL","in":64,"out":1,"hash_ids":[0]}]}`
	input := filepath.Join(dir, "dag.jsonl")
	if err := os.WriteFile(input, []byte(strings.ReplaceAll(dag, "MODEL", deployment.Config.Model)), 0600); err != nil {
		t.Fatal(err)
	}
	hash := strings.Repeat("0", 64)
	manifest := map[string]any{"format_version": 1, "reference_label": "test", "trace_sha256": hash, "binary_sha256": hash, "engine_sha256": hash, "source_hashes": map[string]string{"fixture": hash}, "shapes": map[string]any{"64/1": map[string]any{"input_tokens": 64, "output_tokens": 1, "service_us": 1000, "oracle_request_id": "shape"}}, "requests": map[string]any{"f/0": map[string]any{"trace_id": "f", "session_id": "root", "runtime_session_id": "f/root", "step": 0, "shape": "64/1"}}}
	encoded, err := json.Marshal(manifest)
	if err != nil {
		t.Fatal(err)
	}
	researchBranchGapManifest = filepath.Join(dir, "shape.json")
	if err := os.WriteFile(researchBranchGapManifest, encoded, 0600); err != nil {
		t.Fatal(err)
	}
	researchBranchGapDecisions = filepath.Join(dir, "decisions.jsonl")
	c := &cobra.Command{}
	registerSimConfigFlags(c)
	registerSemiClosedReplayFlags(c)
	c.Flags().StringVar(&replaySessionMode, "session-mode", "fixed", "")
	c.Flags().StringVar(&replayMetricsPath, "metrics-path", "", "")
	reportPath := filepath.Join(dir, "workload.json")
	if err := c.ParseFlags([]string{"--catalog", catalog, "--scenario", kernelTestScenario, "--scenarios", kernelScenariosDir(t), "--registry", kernelRegistryDir(t), "--defaults-filepath", "../defaults.yaml", "--semi-closed-input", input, "--semi-closed-report", reportPath, "--metrics-path", filepath.Join(dir, "metrics.json")}); err != nil {
		t.Fatal(err)
	}
	replayCmd.Run(c, nil)
	data, err := os.ReadFile(reportPath)
	if err != nil {
		t.Fatal(err)
	}
	var report struct {
		Complete bool `json:"complete"`
	}
	if err := json.Unmarshal(data, &report); err != nil {
		t.Fatal(err)
	}
	if !report.Complete {
		t.Fatal("DAG did not complete")
	}
	data, err = os.ReadFile(researchBranchGapDecisions)
	if err != nil {
		t.Fatal(err)
	}
	if len(bytes.Split(bytes.TrimSpace(data), []byte("\n"))) != 4 {
		t.Fatalf("missing admissions: %s", data)
	}
}
