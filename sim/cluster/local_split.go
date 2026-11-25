package cluster

import (
	"encoding/json"
	"fmt"
	"os"
	"sort"

	"github.com/inference-sim/inference-sim/sim"
)

// LocalSplitGateway retains its router for seven native queues. The eighth engine
// admits the largest never-started request across those queues when its native
// batcher has capacity. Native head-of-line blocking applies; infeasible heads are
// not skipped. Existing work, including preempted work, stays on its owner.
type LocalSplitGateway struct {
	Gateway
	manifest requestServiceManifest
	host     *ClusterSimulator
	service  map[string]int64
	events   []LocalSplitEvent
	router   localSplitRouter
}

type localSplitRouter interface {
	SetLocalSplitObserver(func(LocalSplitEvent))
	DetachLocalSplitFlight(*sim.Request) error
}

type LocalSplitEvent struct {
	Kind                string             `json:"kind"`
	AtUs                int64              `json:"at_us"`
	RequestID           string             `json:"request_id"`
	ArrivalUs           int64              `json:"arrival_us"`
	ServiceUs           int64              `json:"service_us"`
	Instance            InstanceID         `json:"instance"`
	FromInstance        InstanceID         `json:"from_instance,omitempty"`
	FirstAdmission      bool               `json:"first_admission,omitempty"`
	CandidateCount      int                `json:"candidate_count,omitempty"`
	CandidateHeadID     string             `json:"candidate_head_id,omitempty"`
	CandidateMinService int64              `json:"candidate_min_service_us,omitempty"`
	CandidateMaxService int64              `json:"candidate_max_service_us,omitempty"`
	Scores              map[string]float64 `json:"scores,omitempty"`
	ReleaseReason       string             `json:"release_reason,omitempty"`
}

func NewLocalSplitGateway(gateway Gateway, manifestPath string) (*LocalSplitGateway, error) {
	m, err := loadRequestServiceManifest(manifestPath)
	if err != nil {
		return nil, fmt.Errorf("local request-split manifest: %w", err)
	}
	return newLocalSplitGateway(gateway, m), nil
}

func newLocalSplitGateway(gateway Gateway, m requestServiceManifest) *LocalSplitGateway {
	return &LocalSplitGateway{Gateway: gateway, manifest: m, service: map[string]int64{}}
}

func (q *LocalSplitGateway) Start(host GatewayHost) error {
	cs, ok := host.(*ClusterSimulator)
	if !ok {
		return fmt.Errorf("local request-split requires the native cluster host")
	}
	if err := ValidateRequestSplitDeployment(cs.config); err != nil {
		return err
	}
	q.host = cs
	cs.localSplit = q
	if router, ok := q.Gateway.(localSplitRouter); ok {
		q.router = router
		router.SetLocalSplitObserver(func(event LocalSplitEvent) {
			event.ServiceUs = q.service[event.RequestID]
			q.events = append(q.events, event)
		})
	}
	for _, inst := range cs.instances {
		if err := inst.sim.WrapBatchFormation(func(native sim.BatchFormation) sim.BatchFormation {
			return &localSplitBatcher{queue: q, instance: inst, native: native}
		}); err != nil {
			return err
		}
	}
	return q.Gateway.Start(localSplitHost{GatewayHost: host})
}

type localSplitHost struct{ GatewayHost }

func (h localSplitHost) Instances() []*InstanceSimulator { return h.GatewayHost.Instances()[1:] }
func (h localSplitHost) EndpointRanks(id InstanceID) []*InstanceSimulator {
	if id == "instance_0" {
		return nil
	}
	return h.GatewayHost.EndpointRanks(id)
}
func (h localSplitHost) Dispatch(req *sim.Request, p Placement) {
	if p.Decode == "instance_0" {
		h.Abort(fmt.Errorf("local request-split cannot route directly to instance_0"))
		return
	}
	h.GatewayHost.Dispatch(req, p)
}

func (q *LocalSplitGateway) OnArrival(req *sim.Request) {
	service, err := q.manifest.service(req)
	if err != nil {
		q.host.Abort(err)
		return
	}
	if _, seen := q.service[req.ID]; seen {
		q.host.Abort(fmt.Errorf("local request-split duplicate request %q", req.ID))
		return
	}
	if req.Deadline != 0 || req.Adapter != "" || req.IsDecodeSubRequest || req.RetainKVOnFinish || req.ProgressIndex != 0 {
		q.host.Abort(fmt.Errorf("local request-split requires fresh requests without deadlines, adapters or retained KV: %s", req.ID))
		return
	}
	q.service[req.ID] = service
	q.Gateway.OnArrival(req)
}

func (q *LocalSplitGateway) OnDispatched(req *sim.Request, at int64) {
	q.record("route", req, at, InstanceID(req.AssignedInstance))
	q.Gateway.OnDispatched(req, at)
}

func (q *LocalSplitGateway) FastForwardIdle(target int64) {
	if g, ok := q.Gateway.(IdleFastForwarder); ok {
		g.FastForwardIdle(target)
	}
}

func (q *LocalSplitGateway) HeldUntil(since int64) int64 {
	if g, ok := q.Gateway.(GatewayHoldHorizon); ok {
		return g.HeldUntil(since)
	}
	return since
}

func (q *LocalSplitGateway) record(kind string, req *sim.Request, at int64, inst InstanceID) {
	q.events = append(q.events, LocalSplitEvent{Kind: kind, AtUs: at, RequestID: req.ID,
		ArrivalUs: req.ArrivalTime, ServiceUs: q.service[req.ID], Instance: inst})
}

func neverStarted(req *sim.Request) bool {
	return req.State == sim.StateQueued && req.ScheduledStepIdx == 0 && req.ProgressIndex == 0
}

func (q *LocalSplitGateway) afterEvent(inst *InstanceSimulator, ev sim.Event) {
	e, ok := ev.(*sim.QueuedEvent)
	if !ok || !neverStarted(e.Request) {
		return
	}
	if _, registered := inst.Metrics().Requests[e.Request.ID]; !registered {
		return
	}
	q.record("ready", e.Request, e.Timestamp(), inst.ID())
	q.host.instances[0].sim.WakeBatchFormation(q.host.Now())
}

func (q *LocalSplitGateway) WriteAudit(path string) error {
	var renderers []splitRendererStats
	if q.host != nil {
		for _, inst := range q.host.instances {
			r := splitRendererStats{Instance: inst.ID(), APIServers: max(1, q.host.config.Frontend.APIServerCount), Workers: q.host.config.Frontend.RendererNumWorkers}
			if renderer := inst.sim.Renderer(); renderer != nil {
				r.Rendered, r.WaitUs = renderer.Rendered(), renderer.WaitTicks()
			}
			renderers = append(renderers, r)
		}
	}
	raw, err := json.MarshalIndent(struct {
		Policy    string               `json:"policy"`
		Events    []LocalSplitEvent    `json:"events"`
		Renderers []splitRendererStats `json:"renderers"`
	}{"native-local-request-split-steal", q.events, renderers}, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, append(raw, '\n'), 0644)
}

type localSplitBatcher struct {
	queue    *LocalSplitGateway
	instance *InstanceSimulator
	native   sim.BatchFormation
}

func (b *localSplitBatcher) HasQueuedWork() bool {
	if b.instance.ID() != "instance_0" {
		return false
	}
	for _, donor := range b.queue.host.instances[1:] {
		for _, req := range donor.sim.WaitQ.Items() {
			if neverStarted(req) {
				return true
			}
		}
	}
	return false
}

func (b *localSplitBatcher) FormBatch(ctx sim.BatchContext) sim.BatchResult {
	q := b.queue
	stealer := b.instance.ID() == "instance_0"
	own := ctx.WaitQ
	if stealer {
		view := &sim.WaitQueue{}
		for _, req := range own.Items() {
			view.Enqueue(req)
		}
		for _, donor := range q.host.instances[1:] {
			for _, req := range donor.sim.WaitQ.Items() {
				if neverStarted(req) {
					view.Enqueue(req)
				}
			}
		}
		ctx.WaitQ = view
	}
	ctx.WaitQ.Reorder(func(reqs []*sim.Request) {
		sort.SliceStable(reqs, func(i, j int) bool {
			a, z := reqs[i], reqs[j]
			if q.service[a.ID] != q.service[z.ID] {
				if stealer {
					return q.service[a.ID] > q.service[z.ID]
				}
				return q.service[a.ID] < q.service[z.ID]
			}
			if a.ArrivalTime != z.ArrivalTime {
				return a.ArrivalTime < z.ArrivalTime
			}
			return a.ID < z.ID
		})
	})
	candidates := append([]*sim.Request(nil), ctx.WaitQ.Items()...)
	result := b.native.FormBatch(ctx)
	for _, preempted := range result.Preempted {
		q.record("preempt", preempted.Request, ctx.Now, b.instance.ID())
	}
	for i, admitted := range result.NewlyScheduled {
		req := admitted.Request
		_, previouslyScheduled := b.instance.Metrics().RequestSchedulingDelays[req.ID]
		kind, from := "admit", InstanceID(req.AssignedInstance)
		if from != b.instance.ID() {
			kind = "steal"
			donor := q.host.instanceByID(from)
			if !donor.sim.WaitQ.Remove(req) {
				panic("local request-split lost donor ownership: " + req.ID)
			}
			rm := donor.Metrics().Requests[req.ID]
			rm.HandledBy = string(b.instance.ID())
			b.instance.Metrics().Requests[req.ID] = rm
			delete(donor.Metrics().Requests, req.ID)
			donor.Metrics().TotalInputTokens -= int(req.InputLen())
			b.instance.Metrics().TotalInputTokens += int(req.InputLen())
			q.host.inFlightRequests[string(from)]--
			q.host.inFlightRequests[string(b.instance.ID())]++
			req.AssignedInstance = string(b.instance.ID())
		}
		q.record(kind, req, ctx.Now, b.instance.ID())
		e := &q.events[len(q.events)-1]
		e.FromInstance, e.FirstAdmission = from, !previouslyScheduled
		e.CandidateCount, e.CandidateHeadID = len(candidates)-i, candidates[i].ID
		x, y := q.service[candidates[i].ID], q.service[candidates[len(candidates)-1].ID]
		e.CandidateMinService, e.CandidateMaxService = min(x, y), max(x, y)
		if kind == "steal" && q.router != nil {
			if err := q.router.DetachLocalSplitFlight(req); err != nil {
				q.host.Abort(err)
			}
		}
	}
	if stealer {
		*own = sim.WaitQueue{}
		for _, req := range ctx.WaitQ.Items() {
			if req.AssignedInstance == string(b.instance.ID()) {
				own.Enqueue(req)
			}
		}
	}
	return result
}
