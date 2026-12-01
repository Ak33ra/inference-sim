package sim

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/sirupsen/logrus"
	"github.com/stretchr/testify/require"
)

func researchSchedulerForTest(t *testing.T, sidecar string) InstanceScheduler {
	t.Helper()
	path := filepath.Join(t.TempDir(), "order.json")
	require.NoError(t, os.WriteFile(path, []byte(sidecar), 0600))
	t.Setenv("BLIS_RESEARCH_ADMISSION_ORDER", path)
	return NewScheduler("research-family-order")
}

func TestResearchFamilyScheduler_OrdersFamiliesThenSlackWithStableTies(t *testing.T) {
	s := researchSchedulerForTest(t, `{"later-family":[2,0],"z":[0,8],"a":[0,8],"urgent":[0,1],"new":[0,8]}`)
	wq := &WaitQueue{}
	for _, id := range []string{"later-family", "z", "a", "urgent"} {
		wq.Enqueue(&Request{ID: id})
	}
	wq.Reorder(func(reqs []*Request) { s.OrderQueue(reqs, 10) })
	ids := func() []string {
		var result []string
		for _, req := range wq.Items() {
			result = append(result, req.ID)
		}
		return result
	}
	require.Equal(t, []string{"urgent", "z", "a", "later-family"}, ids())
	wq.Enqueue(&Request{ID: "new"})
	wq.Reorder(func(reqs []*Request) { s.OrderQueue(reqs, 20) })
	require.Equal(t, []string{"urgent", "z", "a", "new", "later-family"}, ids())
	wq.Reorder(func(reqs []*Request) { s.OrderQueue(reqs, 30) })
	require.Equal(t, []string{"urgent", "z", "a", "new", "later-family"}, ids())
}

func TestResearchFamilyScheduler_ZeroSlackPreservesFamilyFIFO(t *testing.T) {
	s := researchSchedulerForTest(t, `{"z":[1,0],"a":[1,0],"first":[0,0]}`)
	reqs := []*Request{{ID: "z"}, {ID: "first"}, {ID: "a"}}
	s.OrderQueue(reqs, 0)
	require.Equal(t, "first", reqs[0].ID)
	require.Equal(t, "z", reqs[1].ID)
	require.Equal(t, "a", reqs[2].ID)
}

func TestResearchFamilyScheduler_LogsEachDirectedReorderPairOnlyOnce(t *testing.T) {
	s := researchSchedulerForTest(t, `{"fifo":[0,10],"urgent":[0,1]}`)
	var logs bytes.Buffer
	previous := logrus.StandardLogger().Out
	previousLevel := logrus.GetLevel()
	logrus.SetOutput(&logs)
	logrus.SetLevel(logrus.InfoLevel)
	t.Cleanup(func() {
		logrus.SetOutput(previous)
		logrus.SetLevel(previousLevel)
	})
	a, b := &Request{ID: "fifo"}, &Request{ID: "urgent"}
	reqs := []*Request{a, b}
	s.OrderQueue(reqs, 10)
	s.OrderQueue(reqs, 20)
	// Resource-protection ordering can restore this pair on later steps.
	s.OrderQueue([]*Request{a, b}, 30)
	require.Equal(t, 1, strings.Count(logs.String(), "research-family-order reorder"))
	require.Contains(t, logs.String(), "candidates=2")
	require.Contains(t, logs.String(), "previous_slack_us=10 selected_slack_us=1")
}

func TestResearchFamilyScheduler_RejectsInvalidSidecarsAndMissingIDs(t *testing.T) {
	for _, sidecar := range []string{`null`, `{}`, `[]`, `{"a":[0]}`, `{"a":[0,0,0]}`, `{"a":[-1,0]}`, `{"a":[0,-1]}`, `{"a":[0,0.5]}`, `{"a":[0,null]}`, `{"a":["0",0]}`} {
		t.Run(sidecar, func(t *testing.T) {
			require.Panics(t, func() { researchSchedulerForTest(t, sidecar) })
		})
	}
	s := researchSchedulerForTest(t, `{"known":[0,0]}`)
	require.PanicsWithValue(t, `research-family-order: missing request "missing" in sidecar`, func() {
		s.OrderQueue([]*Request{{ID: "missing"}}, 0)
	})
}
