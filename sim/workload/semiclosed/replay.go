package semiclosed

import (
	"fmt"
	"math"
	"sort"
	"strings"

	"github.com/inference-sim/inference-sim/sim"
)

type State string

const (
	Pending   State = "pending"
	Scheduled State = "scheduled"
	Issued    State = "issued"
	Completed State = "completed"
	Failed    State = "failed"
	Blocked   State = "blocked"
	Censored  State = "censored"
)

type Config struct {
	ResearchCAAS *sim.CAASReport
	JoinPolicy   JoinPolicy
	Arrivals     ArrivalConfig
	// CausalTiers is a research routing policy. It charges prompt tokens when a
	// request is admitted and completion tokens only after the request finishes,
	// then sends the request as P1, P2 or P3 according to the two thresholds.
	CausalTiers *CausalTierConfig
}

type CausalTierConfig struct {
	Thresholds            []int64 `json:"thresholds"`
	CompletedOutputWeight int64   `json:"completed_output_weight"`
}

func (c CausalTierConfig) Validate() error {
	if len(c.Thresholds) != 2 || c.Thresholds[0] <= 0 || c.Thresholds[1] <= c.Thresholds[0] {
		return fmt.Errorf("causal tier thresholds must contain two positive, strictly increasing token counts")
	}
	if c.CompletedOutputWeight <= 0 {
		return fmt.Errorf("causal completed-output weight must be positive")
	}
	return nil
}

type requestState struct {
	routingBranchGap           *BranchGapSnapshot
	routingBranchGapBoosted    *bool
	caasHistory                *sim.CAASHistory
	state                      State
	request                    *sim.Request
	terminal                   *sim.Request
	outcome                    State
	arrivalUs                  int64
	terminalUs                 int64
	sent                       bool
	reason                     string
	tierClass                  string
	observedWorkBefore         int64
	observedWorkAfterAdmission int64
	completedOutputCharge      int64
}

// Replay owns lifecycle state on the cluster's event goroutine. Only requests
// whose prerequisites are satisfied enter the cluster's arrival queue.
type Replay struct {
	branchGap          *branchGap
	caas               *sim.CAASReport
	corpus             *Corpus
	policy             JoinPolicy
	deps               []dependency
	states             []requestState
	byID               map[string]int
	started            bool
	finished           bool
	engine             EngineTotals
	engineAvailable    bool
	endUs              int64
	ttfts              map[string]float64
	e2es               map[string]float64
	metricCompletions  map[string]float64
	arrivals           ArrivalConfig
	birthUs            []int64
	causalTiers        *CausalTierConfig
	familyObservedWork []int64
}

func NewReplay(c *Corpus, cfg Config) (*Replay, error) {
	if c == nil || len(c.requests) == 0 {
		return nil, fmt.Errorf("semi-closed replay requires a loaded nonempty corpus")
	}
	if cfg.JoinPolicy == "" {
		cfg.JoinPolicy = TimingInferred
	}
	if c.explicitDeps != nil {
		if cfg.JoinPolicy != TimingInferred && cfg.JoinPolicy != ExplicitDAG {
			return nil, fmt.Errorf("explicit DAG input cannot disable its parent dependencies")
		}
		cfg.JoinPolicy = ExplicitDAG
	} else if cfg.JoinPolicy != TimingInferred && cfg.JoinPolicy != NoJoins {
		return nil, fmt.Errorf("unknown semi-closed join policy %q", cfg.JoinPolicy)
	}
	if cfg.Arrivals.Mode == "" {
		cfg.Arrivals.Mode = "trace"
	}
	var causalTiers *CausalTierConfig
	if cfg.CausalTiers != nil {
		copy := *cfg.CausalTiers
		copy.Thresholds = append([]int64(nil), cfg.CausalTiers.Thresholds...)
		if err := copy.Validate(); err != nil {
			return nil, err
		}
		for _, f := range c.families {
			if f.sloClass != "" {
				return nil, fmt.Errorf("causal tiers cannot be combined with trace slo_class")
			}
		}
		causalTiers = &copy
	}
	births, err := c.arrivals(cfg.Arrivals)
	if err != nil {
		return nil, err
	}
	deps := c.explicitDeps
	if deps == nil {
		deps = c.dependencies(cfg.JoinPolicy)
	}
	for ri, offset := range c.rootOffsetsUs {
		fi := c.sessions[c.requests[ri].session].family
		if births[fi] > math.MaxInt64-offset {
			return nil, fmt.Errorf("root arrival exceeds simulation clock")
		}
	}
	x := &Replay{caas: cfg.ResearchCAAS, corpus: c, policy: cfg.JoinPolicy, deps: deps, arrivals: cfg.Arrivals, birthUs: births,
		causalTiers: causalTiers, familyObservedWork: make([]int64, len(c.families)),
		states: make([]requestState, len(c.requests)), byID: make(map[string]int, len(c.requests))}
	for i, r := range c.requests {
		x.states[i].state = Pending
		x.byID[r.id] = i
	}
	return x, nil
}

func (x *Replay) Start() []*sim.Request {
	if x.started || x.finished {
		return nil
	}
	x.started = true
	var out []*sim.Request
	for ri, d := range x.deps {
		if len(d.prerequisites) != 0 {
			continue
		}
		fi := x.corpus.sessions[x.corpus.requests[ri].session].family
		out = append(out, x.schedule(ri, x.birthUs[fi]+x.corpus.rootOffsetsUs[ri]))
	}
	sort.SliceStable(out, func(i, j int) bool {
		if out[i].ArrivalTime != out[j].ArrivalTime {
			return out[i].ArrivalTime < out[j].ArrivalTime
		}
		return out[i].ID < out[j].ID
	})
	return out
}

func (x *Replay) schedule(i int, due int64) *sim.Request {
	r := x.corpus.requests[i]
	s := &x.states[i]
	s.state, s.arrivalUs = Scheduled, due
	if x.caas != nil {
		s.caasHistory = x.caasAncestry(i)
	}
	s.request = &sim.Request{ID: r.id, ArrivalTime: due, CAASHistory: s.caasHistory,
		SLOClass: x.corpus.families[x.corpus.sessions[r.session].family].sloClass}
	return s.request
}

// RequestServiceTimes binds calibrated prompt/output lengths to the IDs in this replay.
// Multiple copies of a workload share one calibration per distinct shape.
func (x *Replay) RequestServiceTimes(shapes map[string]int64) (map[string]int64, error) {
	sizes := make(map[string]int64, len(x.corpus.requests))
	for _, r := range x.corpus.requests {
		shape := fmt.Sprintf("%d/%d", r.prompt, r.output)
		size := shapes[shape]
		if size <= 0 {
			return nil, fmt.Errorf("request %q has no calibrated service time for shape %s", r.id, shape)
		}
		sizes[r.id] = size
	}
	return sizes, nil
}

func saturatedAdd(a, b int64) int64 {
	if b > math.MaxInt64-a {
		return math.MaxInt64
	}
	return a + b
}

func saturatedMul(a, b int64) int64 {
	if a != 0 && b > math.MaxInt64/a {
		return math.MaxInt64
	}
	return a * b
}

func causalTier(work int64, thresholds []int64) string {
	if work <= thresholds[0] {
		return "P1"
	}
	if work <= thresholds[1] {
		return "P2"
	}
	return "P3"
}

func (x *Replay) Gate(req *sim.Request, now int64) (bool, []*sim.Request) {
	i, ok := x.byID[req.ID]
	if !ok || x.finished {
		return false, nil
	}
	s := &x.states[i]
	if s.terminal == req {
		s.terminal = nil
		if s.outcome == Failed {
			x.fail(i, now, s.reason)
			return false, nil
		}
		s.state, s.terminalUs, s.request = Completed, now, nil
		return false, x.release(i)
	}
	if s.state == Issued && s.request == req && req.Redirected {
		return true, nil
	}
	if s.state != Scheduled || s.request != req {
		return false, nil
	}
	if now != s.arrivalUs {
		x.fail(i, now, "arrival timer fired at the wrong time")
		return false, nil
	}
	r := x.corpus.requests[i]
	if x.causalTiers != nil {
		fi := x.corpus.sessions[r.session].family
		s.observedWorkBefore = x.familyObservedWork[fi]
		x.familyObservedWork[fi] = saturatedAdd(x.familyObservedWork[fi], int64(r.prompt))
		s.observedWorkAfterAdmission = x.familyObservedWork[fi]
		s.tierClass = causalTier(x.familyObservedWork[fi], x.causalTiers.Thresholds)
		req.SLOClass = s.tierClass
	}
	if x.branchGap != nil {
		s.routingBranchGap = x.BranchGapState(req, now)
		boosted := s.routingBranchGap != nil && s.routingBranchGap.Boosted
		s.routingBranchGapBoosted = pointer(boosted)
		s.tierClass = "P3"
		if boosted {
			s.tierClass = "P1"
		}
		req.SLOClass = s.tierClass
	}
	req.InputTokens = make([]sim.TokenID, r.prompt)
	for block, id := range r.blocks {
		for j := block * 64; j < (block+1)*64; j++ {
			req.InputTokens[j] = id
		}
	}
	for j := len(r.blocks) * 64; j < len(req.InputTokens); j++ {
		req.InputTokens[j] = r.suffixToken
	}
	req.OutputTokens = make([]sim.TokenID, r.output)
	for j := range req.OutputTokens {
		req.OutputTokens[j] = r.outputToken
	}
	explicitOutputBudget := max(1, r.output)
	req.MaxOutputLen = explicitOutputBudget
	req.Model, req.Streaming, req.RoundIndex = r.model, r.stream, r.step
	req.ProgramID = sim.ProgramID(x.corpus.families[x.corpus.sessions[r.session].family].id)
	req.SessionID = x.corpus.families[x.corpus.sessions[r.session].family].id + "/" + x.corpus.sessions[r.session].id
	req.State = sim.StateQueued
	s.state, s.sent = Issued, true
	return true, x.release(i)
}

func (x *Replay) OnComplete(req *sim.Request, now int64) []*sim.Request {
	i, ok := x.byID[req.ID]
	if !ok && req.State != sim.StateCompleted {
		stageFailureID := strings.TrimSuffix(strings.TrimSuffix(req.ID, "_prefill"), "_decode")
		i, ok = x.byID[stageFailureID]
	}
	if !ok || x.finished || x.states[i].state != Issued {
		return nil
	}
	r := x.corpus.requests[i]
	if req.State != sim.StateCompleted || req.LengthCapped || req.GeneratedTokens != r.output {
		return x.scheduleTerminal(i, now, Failed, "request failed or completed with a different token count")
	}
	if x.causalTiers != nil && x.states[i].terminal == nil {
		fi := x.corpus.sessions[r.session].family
		charge := saturatedMul(int64(req.GeneratedTokens), x.causalTiers.CompletedOutputWeight)
		x.familyObservedWork[fi] = saturatedAdd(x.familyObservedWork[fi], charge)
		x.states[i].completedOutputCharge = charge
	}
	return x.scheduleTerminal(i, now, Completed, "")
}

func (x *Replay) OnUnserved(req *sim.Request, now int64) []*sim.Request {
	i, ok := x.byID[req.ID]
	if ok && !x.finished && x.states[i].state == Issued {
		return x.scheduleTerminal(i, now, Failed, "request was not served")
	}
	return nil
}

func (x *Replay) scheduleTerminal(i int, now int64, outcome State, reason string) []*sim.Request {
	s := &x.states[i]
	if s.terminal != nil {
		return nil
	}
	s.terminal = &sim.Request{ID: x.corpus.requests[i].id, ArrivalTime: now}
	s.outcome, s.reason = outcome, reason
	return []*sim.Request{s.terminal}
}

func (x *Replay) release(i int) []*sim.Request {
	var out []*sim.Request
	for _, dependent := range x.deps[i].dependents {
		if x.states[dependent].state != Pending {
			continue
		}
		d := x.deps[dependent]
		ready, at := true, int64(0)
		for _, p := range d.prerequisites {
			s := x.states[p.request]
			if p.onSend {
				if !s.sent || s.state == Failed {
					ready = false
					break
				}
				at = max(at, s.arrivalUs)
			} else {
				if s.state != Completed {
					ready = false
					break
				}
				at = max(at, s.terminalUs)
			}
		}
		if !ready {
			continue
		}
		if at > math.MaxInt64-d.delayUs {
			x.fail(dependent, at, "dependency delay exceeds simulation clock")
			continue
		}
		out = append(out, x.schedule(dependent, at+d.delayUs))
	}
	return out
}

func (x *Replay) fail(i int, now int64, reason string) {
	s := &x.states[i]
	s.state, s.terminalUs, s.reason, s.request = Failed, now, reason, nil
	queue := append([]int(nil), x.deps[i].dependents...)
	seen := make(map[int]bool)
	for len(queue) > 0 {
		j := queue[0]
		queue = queue[1:]
		if seen[j] {
			continue
		}
		seen[j] = true
		s := &x.states[j]
		if s.state == Pending || s.state == Scheduled {
			s.state, s.terminalUs, s.reason, s.request = Blocked, now, x.corpus.requests[i].id, nil
			queue = append(queue, x.deps[j].dependents...)
		}
	}
}

// Finish records incomplete work before checking source-to-engine conservation.
func (x *Replay) Finish(now int64, metrics *sim.Metrics) error {
	if !x.finished {
		x.finished, x.endUs = true, now
		for i := range x.states {
			s := &x.states[i]
			if s.state == Pending || s.state == Scheduled || s.state == Issued {
				s.state, s.terminalUs, s.reason = Censored, now, "simulation ended before completion"
			}
			s.request = nil
			s.terminal = nil
		}
		if metrics != nil {
			x.engineAvailable = true
			x.engine = EngineTotals{CompletedRequests: metrics.CompletedRequests, PromptTokens: int64(metrics.TotalInputTokens), OutputTokens: int64(metrics.TotalOutputTokens)}
			x.ttfts = metrics.RequestTTFTs
			x.e2es = metrics.RequestE2Es
			x.metricCompletions = metrics.RequestCompletionTimes
		}
	}
	r := x.Summary()
	if !r.Complete || !r.AccountingMatch {
		return fmt.Errorf("semi-closed replay incomplete or accounting mismatch: states=%v, selected=%+v, engine=%+v", r.States, r.Selected, r.Engine)
	}
	return nil
}

// caasAncestry chooses one completed chain. Send edges retain exactly the
// ancestor snapshot available when the prerequisite was issued, even if it has
// since completed. Equal depths choose the latest prerequisite event, then ID.
func (x *Replay) caasAncestry(i int) *sim.CAASHistory {
	best := sim.CAASHistory{}
	bestAt := int64(-1)
	for _, p := range x.deps[i].prerequisites {
		s := x.states[p.request]
		h := *s.caasHistory
		at, event := s.arrivalUs, "send"
		if !p.onSend {
			h.CompletedTurns++
			h.TotalE2EUs = saturatedAdd(h.TotalE2EUs, s.terminalUs-s.arrivalUs)
			at, event = s.terminalUs, "completion"
		}
		id := x.corpus.requests[p.request].id
		if h.CompletedTurns > best.CompletedTurns || h.CompletedTurns == best.CompletedTurns && (at > bestAt || at == bestAt && id < best.PredecessorID) {
			best, bestAt = h, at
			best.PredecessorID, best.PredecessorEvent = id, event
		}
	}
	return &best
}
