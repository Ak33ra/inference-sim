package sim

import "fmt"

// ExternalQueueBatchFormation can discover prepared work outside the engine's queue.
type ExternalQueueBatchFormation interface {
	BatchFormation
	HasQueuedWork() bool
}

func (s *Simulator) hasExternalQueueWork() bool {
	b, ok := s.batchFormation.(ExternalQueueBatchFormation)
	return ok && b.HasQueuedWork()
}

// WrapBatchFormation installs a queue policy around the native batcher before execution.
// The wrapper must preserve the native batcher's KV and token-budget decisions.
func (s *Simulator) WrapBatchFormation(wrap func(BatchFormation) BatchFormation) error {
	if s.eventsProcessed != 0 || s.HasPendingEvents() || len(s.Metrics.Requests) != 0 {
		return fmt.Errorf("batch formation policy requires a fresh engine")
	}
	s.batchFormation = wrap(s.batchFormation)
	return nil
}

// WakeBatchFormation wakes an engine whose batcher can pull work from another queue.
func (s *Simulator) WakeBatchFormation(at int64) { s.scheduleStepBy(at) }
