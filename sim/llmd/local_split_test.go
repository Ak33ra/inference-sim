package llmd

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/inference-sim/inference-sim/sim/cluster"
)

func TestLocalSplitStockJSQReleasesDonorCreditExactlyOnce(t *testing.T) {
	reqs := testRequests(70, 7, 700, 0)
	refs, shapes := map[string]any{}, map[string]any{}
	for i, req := range reqs {
		req.SessionID, req.RoundIndex = "f/s", i
		req.MaxOutputLen = len(req.OutputTokens)
		req.Streaming = i%2 == 0
		shape := fmt.Sprintf("%d/%d", len(req.InputTokens), len(req.OutputTokens))
		refs[req.ID] = map[string]any{"trace_id": "f", "session_id": "s", "runtime_session_id": "f/s", "step": i, "shape": shape}
		shapes[shape] = map[string]any{"input_tokens": len(req.InputTokens), "output_tokens": len(req.OutputTokens),
			"service_us": len(req.InputTokens) + len(req.OutputTokens)*10, "preparation_us": 0, "oracle_request_id": "oracle/" + shape}
	}
	hash := strings.Repeat("a", 64)
	manifest, err := json.Marshal(map[string]any{"format_version": 1, "trace_sha256": hash, "binary_sha256": hash,
		"engine_sha256": hash, "reference_label": "test isolated service", "source_hashes": map[string]string{"fixture": hash},
		"requests": refs, "shapes": shapes})
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "service.json")
	if err := os.WriteFile(path, manifest, 0600); err != nil {
		t.Fatal(err)
	}
	jsq, err := os.ReadFile("../../research/configs/routers/jsq.yaml")
	if err != nil {
		t.Fatal(err)
	}
	cfg := testDeployment(8)
	cfg.PrefixCachingDisabled = true
	cfg.MaxNumSeqs, cfg.MaxNumBatchedTokens = 2, 64
	native := New(Options{Model: "test-model", EPPFlags: append(DefaultEPPFlags(), "--config-text="+string(jsq))})
	gw, err := cluster.NewLocalSplitGateway(native, path)
	if err != nil {
		t.Fatal(err)
	}
	cs := cluster.NewClusterSimulator(cfg, cluster.NewSliceRequestSource(reqs), nil)
	cs.SetGateway(gw)
	if err := cs.Run(); err != nil {
		t.Fatal(err)
	}
	if cs.AggregatedMetrics().CompletedRequests != len(reqs) || native.flightsDispatched != len(reqs) || native.flightsEnded != len(reqs) || len(native.flights) != 0 {
		t.Fatalf("native request or routing flight was lost or ended twice: %d completed, %d dispatched, %d ended, %d live",
			cs.AggregatedMetrics().CompletedRequests, native.flightsDispatched, native.flightsEnded, len(native.flights))
	}
	if len(native.endpoints) != 7 || native.endpoints["instance_0"] != nil {
		t.Fatal("stealer exposed to the stock router")
	}
	auditPath := filepath.Join(t.TempDir(), "decisions.json")
	if err := gw.WriteAudit(auditPath); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(auditPath)
	if err != nil {
		t.Fatal(err)
	}
	var audit struct {
		Events []cluster.LocalSplitEvent `json:"events"`
	}
	if err := json.Unmarshal(raw, &audit); err != nil {
		t.Fatal(err)
	}
	loads := map[cluster.InstanceID]int{}
	for i := 1; i < 8; i++ {
		loads[cluster.InstanceID(fmt.Sprintf("instance_%d", i))] = 0
	}
	flights, released := map[string]cluster.InstanceID{}, map[string]bool{}
	steals, releases, decisionsAfterSteal := 0, 0, 0
	for _, event := range audit.Events {
		switch event.Kind {
		case "route_decision":
			load, exists := loads[event.Instance]
			if !exists || len(event.Scores) != 7 {
				t.Fatalf("invalid stock JSQ candidates: %+v", event)
			}
			for id, other := range loads {
				if other < load || event.Scores[string(id)] > event.Scores[string(event.Instance)] {
					t.Fatalf("stock JSQ chose %s with load %d over %s with load %d: %+v", event.Instance, load, id, other, event)
				}
			}
			loads[event.Instance]++
			flights[event.RequestID] = event.Instance
			if steals > 0 {
				decisionsAfterSteal++
			}
		case "steal":
			steals++
		case "routing_release":
			if released[event.RequestID] || flights[event.RequestID] != event.Instance {
				t.Fatalf("duplicate or wrong routing release: %+v", event)
			}
			released[event.RequestID] = true
			loads[event.Instance]--
			if event.ReleaseReason == "steal" {
				releases++
			}
		}
	}
	if steals == 0 || releases != steals || decisionsAfterSteal == 0 || len(released) != len(reqs) {
		t.Fatalf("missing real handoff evidence: %d steals, %d releases, %d subsequent decisions", steals, releases, decisionsAfterSteal)
	}
	for id, count := range loads {
		if count != 0 {
			t.Fatalf("%s retained %d credits", id, count)
		}
	}
	for _, req := range reqs {
		if req.AssignedInstance == "instance_0" {
			if err := native.DetachLocalSplitFlight(req); err == nil {
				t.Fatal("accepted duplicate handoff")
			}
			break
		}
	}
}
