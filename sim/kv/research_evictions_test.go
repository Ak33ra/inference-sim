package kv

import (
	"testing"

	"github.com/inference-sim/inference-sim/sim"
)

// Research (branch research/optrouting-prefix): CachedEvictions counts a block reused while it
// still held cached prefix content, and nothing else.
func TestCachedEvictions_CountsOnlyReuseOfCachedBlocks(t *testing.T) {
	// GIVEN a 4-block cache (2 tokens per block) holding r1's two cached, released blocks
	kvc := NewKVCacheState(4, 2)
	r1 := &sim.Request{ID: "r1", InputTokens: []sim.TokenID{1, 2, 3, 4}}
	if !kvc.AllocateKVBlocks(r1, 0, 4, []int64{}) {
		t.Fatal("r1 allocation failed")
	}
	kvc.ReleaseKVBlocks(r1)

	// WHEN r2 (new content) fits in the two never-used blocks
	r2 := &sim.Request{ID: "r2", InputTokens: []sim.TokenID{11, 12, 13, 14}}
	if !kvc.AllocateKVBlocks(r2, 0, 4, []int64{}) {
		t.Fatal("r2 allocation failed")
	}
	// THEN nothing cached was evicted, and r1's prefix is still a hit
	if got := kvc.CachedEvictions(); got != 0 {
		t.Fatalf("CachedEvictions = %d with free blank blocks left, want 0", got)
	}
	if got := len(kvc.GetCachedBlocks(r1.InputTokens)); got != 2 {
		t.Fatalf("r1 prefix: %d cached blocks, want 2", got)
	}

	// WHEN r3 (new content) needs two blocks and only r1's cached blocks are free
	r3 := &sim.Request{ID: "r3", InputTokens: []sim.TokenID{21, 22, 23, 24}}
	if !kvc.AllocateKVBlocks(r3, 0, 4, []int64{}) {
		t.Fatal("r3 allocation failed")
	}
	// THEN both of r1's cached blocks were evicted
	if got := kvc.CachedEvictions(); got != 2 {
		t.Errorf("CachedEvictions = %d after reusing r1's two cached blocks, want 2", got)
	}
	if got := len(kvc.GetCachedBlocks(r1.InputTokens)); got != 0 {
		t.Errorf("r1 prefix: %d cached blocks after eviction, want 0", got)
	}
}
