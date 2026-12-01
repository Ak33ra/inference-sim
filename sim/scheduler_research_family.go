package sim

import (
	"encoding/json"
	"fmt"
	"os"
	"sort"

	"github.com/sirupsen/logrus"
)

// researchFamilyScheduler is an opt-in oracle for local admission experiments.
// The immutable sidecar maps exact request IDs to [family rank, slack in us].
// Ranks identify families globally; their isolation durations determine rank
// upstream. A zero slack for every request gives the family-size-only ablation.
type researchFamilyScheduler struct {
	order       map[string][2]int64
	loggedPairs map[[2]string]bool
}

func newResearchFamilyScheduler() *researchFamilyScheduler {
	path := os.Getenv("BLIS_RESEARCH_ADMISSION_ORDER")
	data, err := os.ReadFile(path)
	if err != nil {
		panic(fmt.Sprintf("research-family-order: read BLIS_RESEARCH_ADMISSION_ORDER: %v", err))
	}
	// Slices let us reject short or long tuples instead of silently padding or
	// truncating them as encoding/json does for fixed-size arrays.
	var raw map[string][]*int64
	if err := json.Unmarshal(data, &raw); err != nil {
		panic(fmt.Sprintf("research-family-order: invalid sidecar: %v", err))
	}
	if len(raw) == 0 {
		panic("research-family-order: sidecar must be a nonempty object")
	}
	s := &researchFamilyScheduler{order: make(map[string][2]int64, len(raw)), loggedPairs: make(map[[2]string]bool)}
	for id, key := range raw {
		if id == "" || len(key) != 2 || key[0] == nil || key[1] == nil || *key[0] < 0 || *key[1] < 0 {
			panic(fmt.Sprintf("research-family-order: request %q must have [nonnegative family_rank, nonnegative slack_us]", id))
		}
		s.order[id] = [2]int64{*key[0], *key[1]}
	}
	return s
}

func (s *researchFamilyScheduler) OrderQueue(reqs []*Request, clock int64) {
	if len(reqs) == 0 {
		return
	}
	first := reqs[0]
	candidates := 0
	for _, req := range reqs {
		key, ok := s.order[req.ID]
		if !ok {
			panic(fmt.Sprintf("research-family-order: missing request %q in sidecar", req.ID))
		}
		if key[0] < s.order[first.ID][0] {
			first, candidates = req, 0
		}
		if key[0] == s.order[first.ID][0] {
			candidates++
		}
	}
	// Equal keys retain queue order, including newly appended arrivals and
	// preempted requests prepended by the existing batch formation policy.
	sort.SliceStable(reqs, func(i, j int) bool {
		a, b := s.order[reqs[i].ID], s.order[reqs[j].ID]
		return a[0] < b[0] || (a[0] == b[0] && a[1] < b[1])
	})
	selected := reqs[0]
	pair := [2]string{first.ID, selected.ID}
	if selected != first && !s.loggedPairs[pair] {
		s.loggedPairs[pair] = true
		// This is a unique directed pair reversal at the queue ordering stage,
		// not an admission. KV-holding precedence and resource limits still apply.
		logrus.Infof("research-family-order reorder clock_us=%d family_rank=%d candidates=%d previous_request=%q selected_request=%q previous_slack_us=%d selected_slack_us=%d",
			clock, s.order[first.ID][0], candidates, first.ID, selected.ID, s.order[first.ID][1], s.order[selected.ID][1])
	}
}
