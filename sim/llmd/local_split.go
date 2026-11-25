package llmd

import (
	"fmt"

	"github.com/inference-sim/blis-schemas/embed"
	"github.com/inference-sim/inference-sim/sim"
	"github.com/inference-sim/inference-sim/sim/cluster"
)

func (g *Gateway) SetLocalSplitObserver(observer func(cluster.LocalSplitEvent)) {
	g.localSplitObserver = observer
}

// DetachLocalSplitFlight releases the donor's routing credit at a native queue
// handoff. The embedded contract exposes only response termination, so this ends
// the router-only flight with Error; the simulator still completes the request.
// Removing the flight suppresses subsequent router response callbacks and prevents
// a second release. No engine timeout, eviction, rejection or completion is emitted.
func (g *Gateway) DetachLocalSplitFlight(req *sim.Request) error {
	f := g.flights[req.ID]
	if g.localSplitObserver == nil || f == nil || !f.dispatched || f.done {
		return fmt.Errorf("local request-split cannot detach inactive flight %q", req.ID)
	}
	f.fl.Terminate(embed.Error)
	g.flightsEnded++
	g.localSplitObserver(cluster.LocalSplitEvent{Kind: "routing_release", AtUs: g.host.Now(), RequestID: req.ID,
		ArrivalUs: req.ArrivalTime, Instance: f.routingInstance, ReleaseReason: "steal"})
	g.endFlight(f)
	g.rt.co.settle()
	return nil
}
