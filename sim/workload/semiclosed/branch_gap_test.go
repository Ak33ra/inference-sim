package semiclosed

import (
	"github.com/inference-sim/inference-sim/sim"
	"strings"
	"testing"
)

func gapReplay(t *testing.T, costs map[string]int64, threshold int64) *Replay {
	t.Helper()
	x, err := NewReplay(loadDAGTest(t, forkDAG), Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err = x.EnableBranchGap(costs, threshold); err != nil {
		t.Fatal(err)
	}
	return x
}

func TestBranchGapLiveQueueCatchupAndPreemption(t *testing.T) {
	x := gapReplay(t, map[string]int64{"65/2": 10, "64/0": 100, "64/3": 200, "65/1": 10}, 50)
	root := x.Start()[0]
	admit(t, x, root)
	if root.SLOClass != "P3" {
		t.Fatal("shared prefix boosted")
	}
	children := complete(x, root, 100)
	a, b := findRequest(t, children, "f/2"), findRequest(t, children, "f/1")
	admit(t, x, a)
	admit(t, x, b)
	if a.SLOClass != "P3" || b.SLOClass != "P1" {
		t.Fatal("wrong routing classes", a.SLOClass, b.SLOClass)
	}
	now := b.ArrivalTime
	if !x.BranchGapBoosted(b, now+5000) {
		t.Fatal("queued service aged")
	}
	x.BranchGapAdmitted(b, now)
	x.BranchGapAdmitted(b, now+30)
	if !x.BranchGapBoosted(b, now+50) {
		t.Fatal("threshold equality or repeated admission reset")
	}
	if x.BranchGapBoosted(b, now+51) {
		t.Fatal("boost remained below threshold")
	}
	if x.BranchGapBoosted(a, now+100) || x.BranchGapBoosted(b, now+100) {
		t.Fatal("tied branches boosted")
	}
	if !x.BranchGapBoosted(a, now+151) {
		t.Fatal("queued sibling did not become leader")
	}
	x.BranchGapPreempted(b, now+151)
	if !x.BranchGapBoosted(b, now+999) {
		t.Fatal("preempted service did not conservatively reset")
	}
	complete(x, a, now+1000)
	snap := x.BranchGapState(b, now+1000)
	if snap == nil || snap.RunnerUpRemainingUs != 0 || !snap.Boosted {
		t.Fatalf("completed rival must remain zero: %+v", snap)
	}
	x.BranchGapAdmitted(b, now+1000)
	if x.BranchGapBoosted(b, now+2000) {
		t.Fatal("service residual did not clamp to zero")
	}
	rows := x.Summary().Requests
	for _, row := range rows {
		if row.ArrivalUs != nil && row.RoutingBranchGapBoosted == nil {
			t.Fatal("missing routing audit")
		}
	}
}

func TestZeroBranchGapBoostsOnlyAStrictLead(t *testing.T) {
	x := gapReplay(t, map[string]int64{"65/2": 10, "64/0": 100, "64/3": 101, "65/1": 10}, 0)
	root := x.Start()[0]
	admit(t, x, root)
	children := complete(x, root, 100)
	short, long := findRequest(t, children, "f/2"), findRequest(t, children, "f/1")
	admit(t, x, short)
	admit(t, x, long)
	now := long.ArrivalTime
	if !x.BranchGapBoosted(long, now) || x.BranchGapBoosted(short, now) {
		t.Fatal("expected only the branch with a one-microsecond lead to qualify")
	}
	x.BranchGapAdmitted(long, now)
	if x.BranchGapBoosted(short, now+1) || x.BranchGapBoosted(long, now+1) {
		t.Fatal("equal remaining times should keep both branches in FCFS")
	}
}

// Build a single divergence with a sequential child and a root continuation.
func TestBranchGapSuffixDelayAndParentContinuation(t *testing.T) {
	c := &Corpus{
		families: []family{{id: "f", root: 0, sessions: []int{0, 1}}},
		sessions: []session{{id: "f", family: 0, requests: []int{0, 3, 4}}, {id: "a", family: 0, requests: []int{1, 2}}},
		requests: []request{{id: "prefix", session: 0, prompt: 1}, {id: "a1", session: 1, prompt: 2}, {id: "a2", session: 1, prompt: 3}, {id: "parent", session: 0, prompt: 4}, {id: "join", session: 0, prompt: 5}},
		explicitDeps: []dependency{
			{dependents: []int{1, 3}},
			{prerequisites: []prerequisite{{request: 0}}, dependents: []int{2}, delayUs: 30},
			{prerequisites: []prerequisite{{request: 1}}, dependents: []int{4}, delayUs: 40},
			{prerequisites: []prerequisite{{request: 0}}, dependents: []int{4}, delayUs: 10},
			{prerequisites: []prerequisite{{request: 2}, {request: 3}}, delayUs: 9999},
		},
	}
	x, err := NewReplay(c, Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err = x.EnableBranchGap(map[string]int64{"1/0": 9999, "2/0": 100, "3/0": 200, "4/0": 320, "5/0": 9999}, 5); err != nil {
		t.Fatal(err)
	}
	root := x.Start()[0]
	admit(t, x, root)
	next := complete(x, root, 1000)
	a, p := findRequest(t, next, "a1"), findRequest(t, next, "parent")
	// child = 30+100+40+200=370; parent=10+320=330.
	snap := x.BranchGapState(a, 1000)
	if snap == nil || snap.RemainingUs != 370 || snap.RunnerUpRemainingUs != 330 {
		t.Fatalf("bad branch suffix: %+v", snap)
	}
	// Only the unreleased child's initial delay still counts down.
	admit(t, x, p)
	snap = x.BranchGapState(a, 1020)
	if snap.RemainingUs != 350 || snap.RunnerUpRemainingUs != 320 {
		t.Fatalf("bad release countdown: %+v", snap)
	}
	admit(t, x, a)
	x.BranchGapAdmitted(a, 1030)
	snap = x.BranchGapState(a, 1080)
	if snap.RemainingUs != 290 || snap.LeaderRemainingUs != 320 || !x.BranchGapBoosted(p, 1080) {
		t.Fatalf("parent continuation did not take lead: %+v", snap)
	}
	a2 := complete(x, a, 1100)[0]
	snap = x.BranchGapState(a2, 1110)
	if snap.RemainingUs != 230 {
		t.Fatalf("actual completion must anchor inter-call delay: %+v", snap)
	}
	if x.BranchGapBoosted(&sim.Request{ID: "prefix"}, 1110) || x.BranchGapBoosted(&sim.Request{ID: "join"}, 1110) {
		t.Fatal("common work boosted")
	}
}

func TestBranchGapRejectsUnsupportedAndKeepsDefaults(t *testing.T) {
	x, err := NewReplay(loadDAGTest(t, forkDAG), Config{})
	if err != nil {
		t.Fatal(err)
	}
	for _, r := range x.Summary().Requests {
		if r.RoutingBranchGapBoosted != nil || r.RoutingBranchGap != nil {
			t.Fatal("default report changed")
		}
	}
	if x.BranchGapBoosted(&sim.Request{ID: "f/1"}, 0) {
		t.Fatal("disabled oracle active")
	}
	if err = x.EnableBranchGap(nil, 1); err == nil {
		t.Fatal("missing calibration accepted")
	}
	if err = x.EnableBranchGap(nil, -1); err == nil {
		t.Fatal("negative threshold accepted")
	}
}

func TestBranchGapLinearJoinAndBackgroundNeverBoost(t *testing.T) {
	data := strings.Replace(forkDAG, `"parent_ids":[0,2,1]`, `"parent_ids":[0,2]`, 1)
	x, err := NewReplay(loadDAGTest(t, data), Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err = x.EnableBranchGap(map[string]int64{"65/2": 10, "64/0": 100000, "64/3": 200000, "65/1": 10}, 0); err != nil {
		t.Fatal(err)
	}
	root := x.Start()[0]
	admit(t, x, root)
	children := complete(x, root, 100)
	for _, req := range children {
		admit(t, x, req)
		if x.BranchGapBoosted(req, req.ArrivalTime) || req.SLOClass != "P3" {
			t.Fatalf("linear/background call boosted: %s", req.ID)
		}
	}
}

func TestBranchGapRejectsDifferentAnchors(t *testing.T) {
	// The parent continuation forks another branch later. This cannot be reduced
	// to disjoint sequential tails with one shared anchor.
	c := &Corpus{
		families: []family{{id: "f", root: 0, sessions: []int{0}}},
		sessions: []session{{id: "f", family: 0, requests: []int{0, 1, 2, 3, 4, 5}}},
		requests: []request{{id: "0", prompt: 1}, {id: "1", prompt: 1}, {id: "2", prompt: 1}, {id: "3", prompt: 1}, {id: "4", prompt: 1}, {id: "5", prompt: 1}},
		explicitDeps: []dependency{
			{}, {prerequisites: []prerequisite{{request: 0}}}, {prerequisites: []prerequisite{{request: 0}}},
			{prerequisites: []prerequisite{{request: 2}}}, {prerequisites: []prerequisite{{request: 2}}},
			{prerequisites: []prerequisite{{request: 1}, {request: 3}, {request: 4}}},
		},
	}
	x, err := NewReplay(c, Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err = x.EnableBranchGap(map[string]int64{"1/0": 1}, 0); err == nil || !strings.Contains(err.Error(), "shared divergence anchor") {
		t.Fatalf("unsupported topology accepted: %v", err)
	}
}

func TestBranchGapIndependentGroupsWithRepeatedSessionLabels(t *testing.T) {
	data := forkDAG + "\n" + strings.Replace(forkDAG, `"id":"f"`, `"id":"g"`, 1)
	x, err := NewReplay(loadDAGTest(t, data), Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err = x.EnableBranchGap(map[string]int64{"65/2": 10, "64/0": 100, "64/3": 200, "65/1": 10}, 50); err != nil {
		t.Fatal(err)
	}
	roots := x.Start()
	var slow []*sim.Request
	for _, root := range roots {
		admit(t, x, root)
		children := complete(x, root, 100)
		for _, req := range children {
			admit(t, x, req)
			if strings.HasSuffix(req.ID, "/1") {
				slow = append(slow, req)
			}
		}
	}
	x.BranchGapAdmitted(slow[0], 1100)
	if x.BranchGapBoosted(slow[0], 1200) || !x.BranchGapBoosted(slow[1], 1200) {
		t.Fatal("service progress leaked across repeated session labels")
	}
}
