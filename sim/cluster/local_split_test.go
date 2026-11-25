package cluster

import (
	"reflect"
	"testing"

	"github.com/inference-sim/inference-sim/sim"
)

type localSplitLatency struct {
	sim.LatencyModel
	prepared map[string]int
}

func (l *localSplitLatency) QueueingTime(req *sim.Request) int64 {
	l.prepared[req.ID]++
	return 13
}

func TestLocalSplitNativeQueuesConserveAndChooseExtremes(t *testing.T) {
	run := func() []LocalSplitEvent {
		reqs, manifest := requestSplitFixture(72)
		latency := &localSplitLatency{LatencyModel: testFakeZeroQueueing(), prepared: map[string]int{}}
		cfg := splitTestConfig(8)
		cfg.LatencyModel = latency
		cs := NewClusterSimulator(cfg, NewSliceRequestSource(reqs), nil)
		gw := newLocalSplitGateway(&fakeGateway{}, manifest)
		cs.SetGateway(gw)
		mustRun(t, cs)
		ready := map[string]LocalSplitEvent{}
		routes, firstAdmissions := map[string]int{}, map[string]int{}
		localChoices, stealChoices := 0, 0
		for _, event := range gw.events {
			switch event.Kind {
			case "route":
				routes[event.RequestID]++
				if event.Instance == "instance_0" {
					t.Fatal("request routed directly to stealer")
				}
			case "ready":
				ready[event.RequestID] = event
			case "admit", "steal":
				if !event.FirstAdmission {
					t.Fatal("unexpected preemption in unconstrained fixture")
				}
				firstAdmissions[event.RequestID]++
				largest := event.Instance == "instance_0"
				count := 0
				for _, other := range ready {
					if !largest && other.Instance != event.Instance {
						continue
					}
					count++
					ahead := other.ServiceUs < event.ServiceUs
					if largest {
						ahead = other.ServiceUs > event.ServiceUs
					}
					if other.ServiceUs == event.ServiceUs {
						ahead = other.ArrivalUs < event.ArrivalUs || other.ArrivalUs == event.ArrivalUs && other.RequestID < event.RequestID
					}
					if ahead {
						t.Fatalf("%s chose %s before %s", event.Instance, event.RequestID, other.RequestID)
					}
				}
				if event.CandidateCount != count || event.CandidateHeadID != event.RequestID {
					t.Fatalf("choice evidence differs from actual queues: %+v, count %d", event, count)
				}
				if event.ServiceUs != event.CandidateMinService && !largest || event.ServiceUs != event.CandidateMaxService && largest {
					t.Fatalf("incorrect extrema evidence: %+v", event)
				}
				if event.CandidateCount > 1 {
					if largest {
						stealChoices++
					} else {
						localChoices++
					}
				}
				delete(ready, event.RequestID)
			}
		}
		if len(ready) != 0 || localChoices == 0 || stealChoices == 0 {
			t.Fatalf("missing real queue choices: pending %d, local %d, steals %d", len(ready), localChoices, stealChoices)
		}
		input := map[string]int{}
		for _, req := range reqs {
			if routes[req.ID] != 1 || firstAdmissions[req.ID] != 1 || latency.prepared[req.ID] != 1 {
				t.Fatalf("%s route/admit/prepare counted %d/%d/%d", req.ID, routes[req.ID], firstAdmissions[req.ID], latency.prepared[req.ID])
			}
			input[req.AssignedInstance] += int(req.InputLen())
		}
		seen := map[string]bool{}
		for _, inst := range cs.instances {
			if inst.Metrics().TotalInputTokens != input[string(inst.ID())] || cs.inFlightRequests[string(inst.ID())] != 0 {
				t.Fatalf("ownership accounting differs on %s", inst.ID())
			}
			for id, rm := range inst.Metrics().Requests {
				if seen[id] {
					t.Fatalf("metrics duplicated across engines: %s", id)
				}
				if rm.HandledBy != string(inst.ID()) {
					t.Fatalf("%s metrics retain wrong owner %s", id, rm.HandledBy)
				}
				seen[id] = true
			}
		}
		if len(seen) != len(reqs) || cs.AggregatedMetrics().CompletedRequests != len(reqs) {
			t.Fatal("lost requests")
		}
		assertClusterINV1Conservation(t, cs, len(reqs), 0, "local split")
		return gw.events
	}
	if a, b := run(), run(); !reflect.DeepEqual(a, b) {
		t.Fatal("local SPLIT decisions are not deterministic")
	}
}

func TestLocalSplitTransfersOnlyNativeAdmissions(t *testing.T) {
	reqs, manifest := requestSplitFixture(3)
	cs := NewClusterSimulator(splitTestConfig(8), NewSliceRequestSource(nil), nil)
	gw := newLocalSplitGateway(&fakeGateway{}, manifest)
	if err := gw.Start(cs); err != nil {
		t.Fatal(err)
	}
	stealer, donor := cs.instances[0], cs.instances[1]
	for _, req := range reqs {
		req.AssignedInstance = string(donor.ID())
		gw.service[req.ID], _ = manifest.service(req)
		donor.sim.WaitQ.Enqueue(req)
		donor.Metrics().Requests[req.ID] = sim.NewRequestMetrics(req, 0)
		donor.Metrics().TotalInputTokens += int(req.InputLen())
		cs.inFlightRequests[string(donor.ID())]++
	}
	// The largest request has already run and been preempted on its owner.
	reqs[0].ScheduledStepIdx = 1
	batcher := &localSplitBatcher{queue: gw, instance: stealer, native: sim.NewBatchFormation("")}
	ctx := sim.BatchContext{WaitQ: stealer.sim.WaitQ, RunningBatch: &sim.Batch{},
		KVCache: stealer.sim.KVCache, MaxNumBatchedTokens: 8, MaxNumSeqs: 0,
		ComputedTokens: map[string]int64{}, PrefixCachingDisabled: true, StepCount: 1}
	result := batcher.FormBatch(ctx)
	if len(result.NewlyScheduled) != 0 || donor.QueueDepth() != 3 || stealer.QueueDepth() != 0 || len(stealer.Metrics().Requests) != 0 {
		t.Fatal("full stealer took ownership without native admission")
	}
	ctx.MaxNumSeqs = 1
	result = batcher.FormBatch(ctx)
	if len(result.NewlyScheduled) != 1 || result.NewlyScheduled[0].Request != reqs[1] {
		t.Fatal("stealer did not select largest never-started request")
	}
	if donor.QueueDepth() != 2 || reqs[0].AssignedInstance != string(donor.ID()) || reqs[1].AssignedInstance != string(stealer.ID()) {
		t.Fatal("wrong request moved")
	}
}

func TestLocalSplitValidatesIdentityAndShape(t *testing.T) {
	for _, alter := range []func(*sim.Request){
		func(r *sim.Request) { r.SessionID = "other" },
		func(r *sim.Request) { r.InputTokens = append(r.InputTokens, 0) },
		func(r *sim.Request) { r.MaxOutputLen++ },
		func(r *sim.Request) { r.Deadline = 100 },
	} {
		reqs, manifest := requestSplitFixture(1)
		alter(reqs[0])
		cs := NewClusterSimulator(splitTestConfig(8), NewSliceRequestSource(reqs), nil)
		cs.SetGateway(newLocalSplitGateway(&fakeGateway{}, manifest))
		if err := cs.Run(); err == nil {
			t.Fatal("accepted invalid request")
		}
	}
}

func TestLocalSplitPreemptedRequestsStayOnTheirOwner(t *testing.T) {
	reqs, manifest := requestSplitFixture(32)
	manifest.Shapes = map[string]requestServiceShape{"4/48": {InputTokens: 4, OutputTokens: 48, ServiceUs: 1000, OracleRequestID: "oracle"}}
	for _, req := range reqs {
		req.InputTokens, req.OutputTokens, req.MaxOutputLen = make([]sim.TokenID, 4), make([]sim.TokenID, 48), 48
		ref := manifest.Requests[req.ID]
		ref.Shape = "4/48"
		manifest.Requests[req.ID] = ref
	}
	cfg := splitTestConfig(8)
	cfg.KVCacheConfig = sim.NewKVCacheConfig(4, 16, 0, 0, 0, 0)
	cfg.MaxNumSeqs, cfg.MaxNumBatchedTokens = 4, 16
	cs := NewClusterSimulator(cfg, NewSliceRequestSource(reqs), nil)
	gw := newLocalSplitGateway(&fakeGateway{}, manifest)
	cs.SetGateway(gw)
	mustRun(t, cs)
	started := map[string]InstanceID{}
	waiting := map[string]InstanceID{}
	preemptions, stealerPreemptions := int64(0), 0
	for _, event := range gw.events {
		switch event.Kind {
		case "ready":
			waiting[event.RequestID] = event.Instance
		case "preempt":
			preemptions++
			if event.Instance == "instance_0" {
				stealerPreemptions++
			}
			if started[event.RequestID] != event.Instance {
				t.Fatal("preemption changed owner")
			}
			waiting[event.RequestID] = event.Instance
		case "steal", "admit":
			count := 0
			for id, owner := range waiting {
				if owner == event.Instance || event.Instance == "instance_0" && started[id] == "" {
					count++
				}
			}
			if event.CandidateCount != count || event.CandidateHeadID != event.RequestID {
				t.Fatalf("cannot reconstruct candidate queues after preemption: %+v, count %d", event, count)
			}
			if owner, exists := started[event.RequestID]; exists {
				if event.Kind == "steal" || owner != event.Instance || event.FirstAdmission {
					t.Fatal("previously started work moved or counted twice")
				}
			} else if !event.FirstAdmission {
				t.Fatal("first admission not counted")
			}
			started[event.RequestID] = event.Instance
			delete(waiting, event.RequestID)
		}
	}
	if preemptions == 0 || stealerPreemptions == 0 || preemptions != cs.AggregatedMetrics().PreemptionCount {
		t.Fatalf("preemption audit incomplete: %d total, %d stealer, metrics %d", preemptions, stealerPreemptions, cs.AggregatedMetrics().PreemptionCount)
	}
	if len(waiting) != 0 || len(started) != len(reqs) || cs.AggregatedMetrics().CompletedRequests != len(reqs) {
		t.Fatal("preemptions lost requests")
	}
	assertClusterINV1Conservation(t, cs, len(reqs), 0, "local split with preemption")
}
