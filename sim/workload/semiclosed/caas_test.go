package semiclosed

import (
	"github.com/inference-sim/inference-sim/sim"
	"testing"
)

func TestCAASHistoryUsesSingleObservedChainAndFrozenSend(t *testing.T) {
	x := newFixtureReplay(t, TimingInferred)
	x.caas = sim.NewCAASReport()
	// Use existing corpus IDs but controlled online lifecycle states. No source
	// timing, token count, or sibling total enters the ancestry calculation.
	if len(x.states) < 3 {
		t.Fatal("fixture too small")
	}
	x.states[0] = requestState{caasHistory: &sim.CAASHistory{CompletedTurns: 2, TotalE2EUs: 100}, arrivalUs: 10, terminalUs: 1010, state: Completed}
	x.states[1] = requestState{caasHistory: &sim.CAASHistory{CompletedTurns: 1, TotalE2EUs: 9000}, arrivalUs: 20, terminalUs: 5010, state: Completed}
	x.deps[2].prerequisites = []prerequisite{{request: 0}, {request: 1}}
	h := x.caasAncestry(2)
	if h.CompletedTurns != 3 || h.TotalE2EUs != 1100 || h.PredecessorID != x.corpus.requests[0].id {
		t.Fatalf("summed siblings or chose later shallow chain: %+v", h)
	}
	x.deps[2].prerequisites[0].onSend = true
	h = x.caasAncestry(2)
	if h.CompletedTurns != 2 || h.TotalE2EUs != 13990 || h.PredecessorID != x.corpus.requests[1].id {
		t.Fatalf("equal depth did not choose latest event: %+v", h)
	}
	x.deps[2].prerequisites = x.deps[2].prerequisites[:1]
	h = x.caasAncestry(2)
	if h.CompletedTurns != 2 || h.TotalE2EUs != 100 || h.PredecessorEvent != "send" {
		t.Fatalf("send leaked later completion: %+v", h)
	}
	x.states[0].terminalUs = 99999
	if h.TotalE2EUs != 100 {
		t.Fatal("history mutated")
	}
	x.deps[2].prerequisites = nil
	h = x.caasAncestry(2)
	if h.CompletedTurns != 0 || h.TotalE2EUs != 0 {
		t.Fatal("root history not empty")
	}
}
