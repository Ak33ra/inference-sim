package semiclosed

import (
	"fmt"
	"slices"

	"github.com/inference-sim/inference-sim/sim"
)

// BranchGapSnapshot describes a live comparison, excluding the common join call.
type BranchGapSnapshot struct {
	JoinID              string `json:"join_id"`
	BranchIndex         int    `json:"branch_index"`
	RemainingUs         int64  `json:"remaining_us"`
	LeaderRemainingUs   int64  `json:"leader_remaining_us"`
	RunnerUpRemainingUs int64  `json:"runner_up_remaining_us"`
	Boosted             bool   `json:"boosted"`
}

type gapBranch struct {
	requests []int
	suffix   []int64
	next     int
}

type gapGroup struct {
	join, anchor int
	competing    bool
	branches     []gapBranch
}

type gapMembership struct{ group, branch int }

type branchGap struct {
	threshold int64
	service   []int64
	admitted  []int64
	running   []bool
	groups    []gapGroup
	members   [][]gapMembership
}

// EnableBranchGap enables a clairvoyant isolated-service oracle before Start.
// Each join must have disjoint sequential incoming tails sharing one divergence
// anchor. Nested joins are supported as anchors, but not inside an incoming tail.
// Nonjoining/background calls never become members. Delays after the common join
// are excluded, as they cannot affect which incoming branch finishes last.
func (x *Replay) EnableBranchGap(shapes map[string]int64, thresholdUs int64) error {
	if x.started || x.finished {
		return fmt.Errorf("branch gap must be enabled before replay starts")
	}
	if x.policy != ExplicitDAG {
		return fmt.Errorf("branch gap requires explicit DAG input")
	}
	if thresholdUs < 0 {
		return fmt.Errorf("branch gap threshold must be nonnegative")
	}
	if x.causalTiers != nil {
		return fmt.Errorf("branch gap cannot be combined with causal tiers")
	}
	for _, f := range x.corpus.families {
		if f.sloClass != "" {
			return fmt.Errorf("branch gap cannot be combined with trace slo_class")
		}
	}
	sizes, err := x.RequestServiceTimes(shapes)
	if err != nil {
		return err
	}
	n := len(x.states)
	g := &branchGap{threshold: thresholdUs, service: make([]int64, n), admitted: make([]int64, n), running: make([]bool, n), members: make([][]gapMembership, n)}
	for i, r := range x.corpus.requests {
		g.service[i] = sizes[r.id]
	}
	for join, d := range x.deps {
		if len(d.prerequisites) < 2 {
			continue
		}
		paths := make([][]int, len(d.prerequisites))
		counts := make(map[int]int)
		for b, p := range d.prerequisites {
			for i := p.request; ; {
				paths[b] = append(paths[b], i)
				counts[i]++
				prev := x.deps[i].prerequisites
				if len(prev) != 1 {
					break
				}
				i = prev[0].request
			}
		}
		group := gapGroup{join: join, anchor: -1}
		for _, path := range paths {
			tail := []int{}
			anchor := -1
			for _, i := range path {
				if counts[i] > 1 {
					anchor = i
					break
				}
				if len(x.deps[i].prerequisites) > 1 {
					return fmt.Errorf("branch gap join %q has a nested join inside an incoming branch", x.corpus.requests[join].id)
				}
				tail = append(tail, i)
			}
			if anchor < 0 || group.anchor >= 0 && group.anchor != anchor {
				return fmt.Errorf("branch gap join %q requires one shared divergence anchor", x.corpus.requests[join].id)
			}
			group.anchor = anchor
			slices.Reverse(tail)
			branch := gapBranch{requests: tail, suffix: make([]int64, len(tail)+1)}
			for k := len(tail) - 1; k >= 0; k-- {
				branch.suffix[k] = saturatedAdd(branch.suffix[k+1], saturatedAdd(g.service[tail[k]], x.deps[tail[k]].delayUs))
			}
			group.branches = append(group.branches, branch)
		}
		nonempty := 0
		for _, b := range group.branches {
			if len(b.requests) > 0 {
				nonempty++
			}
		}
		group.competing = nonempty >= 2
		gi := len(g.groups)
		for bi, b := range group.branches {
			for _, i := range b.requests {
				g.members[i] = append(g.members[i], gapMembership{gi, bi})
			}
		}
		g.groups = append(g.groups, group)
	}
	x.branchGap = g
	return nil
}

// BranchGapAdmitted starts service aging only when the local scheduler admits
// the request. Repeated calls during one uninterrupted admission are harmless.
func (x *Replay) BranchGapAdmitted(req *sim.Request, now int64) {
	if x.branchGap == nil || req == nil {
		return
	}
	i, ok := x.byID[req.ID]
	if !ok || x.states[i].state != Issued || x.branchGap.running[i] {
		return
	}
	x.branchGap.admitted[i], x.branchGap.running[i] = now, true
}

// BranchGapPreempted conservatively resets the service estimate to the full
// calibrated cost. Waiting after preemption must not consume service credit.
func (x *Replay) BranchGapPreempted(req *sim.Request, now int64) {
	if x.branchGap == nil || req == nil {
		return
	}
	if i, ok := x.byID[req.ID]; ok {
		x.branchGap.running[i] = false
	}
}

func (x *Replay) branchRemaining(b *gapBranch, now int64) int64 {
	g := x.branchGap
	for b.next < len(b.requests) && x.states[b.requests[b.next]].state == Completed {
		b.next++
	}
	if b.next == len(b.requests) {
		return 0
	}
	i := b.requests[b.next]
	s := x.states[i]
	service := g.service[i]
	if g.running[i] {
		service = max(0, service-max(0, now-g.admitted[i]))
	}
	delay := int64(0)
	if s.state == Scheduled {
		delay = max(0, s.arrivalUs-now)
	}
	if s.state == Pending {
		// The previous branch call (or shared anchor) is complete. Use its actual
		// terminal time, even when the release event has not yet been processed.
		parent := x.deps[i].prerequisites[0].request
		delay = max(0, saturatedAdd(x.states[parent].terminalUs, x.deps[i].delayUs)-now)
	}
	return saturatedAdd(saturatedAdd(delay, service), b.suffix[b.next+1])
}

// BranchGapState recomputes remaining times at the queried simulation clock.
// Finished rivals remain in the comparison at zero until the join releases.
func (x *Replay) BranchGapState(req *sim.Request, now int64) *BranchGapSnapshot {
	if x.branchGap == nil || req == nil || x.finished {
		return nil
	}
	i, ok := x.byID[req.ID]
	if !ok {
		return nil
	}
	state := x.states[i].state
	if state != Pending && state != Scheduled && state != Issued {
		return nil
	}
	g := x.branchGap
	var result *BranchGapSnapshot
	for _, m := range g.members[i] {
		group := &g.groups[m.group]
		if x.states[group.anchor].state != Completed || x.states[group.join].state != Pending {
			continue
		}
		leader, runner, own := int64(0), int64(0), int64(0)
		valid := true
		for bi := range group.branches {
			b := &group.branches[bi]
			remaining := x.branchRemaining(b, now)
			if b.next < len(b.requests) {
				s := x.states[b.requests[b.next]].state
				if s == Failed || s == Blocked || s == Censored {
					valid = false
				}
			}
			if bi == m.branch {
				own = remaining
			}
			if remaining > leader {
				runner, leader = leader, remaining
			} else if remaining > runner {
				runner = remaining
			}
		}
		if !valid {
			continue
		}
		boosted := group.competing && own == leader && leader > runner && leader-runner >= g.threshold
		snapshot := &BranchGapSnapshot{JoinID: x.corpus.requests[group.join].id, BranchIndex: m.branch, RemainingUs: own, LeaderRemainingUs: leader, RunnerUpRemainingUs: runner, Boosted: boosted}
		if boosted {
			return snapshot
		}
		if result == nil {
			result = snapshot
		}
	}
	return result
}

func (x *Replay) BranchGapBoosted(req *sim.Request, now int64) bool {
	snapshot := x.BranchGapState(req, now)
	return snapshot != nil && snapshot.Boosted
}
