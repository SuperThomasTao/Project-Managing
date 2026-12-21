//! In-process event bus backing `/api/events`: a 500-event replay ring and a
//! broadcast channel for live subscribers.

use std::collections::VecDeque;
use std::sync::Mutex;

use sa_proto::Event;
use tokio::sync::broadcast;

use crate::store::now_iso;

pub const RING_CAPACITY: usize = 500;
const BROADCAST_CAPACITY: usize = 1024;

struct Inner {
    seq: u64,
    ring: VecDeque<Event>,
}

pub struct EventBus {
    inner: Mutex<Inner>,
    sender: broadcast::Sender<Event>,
}

impl Default for EventBus {
    fn default() -> Self {
        Self::new()
    }
}

impl EventBus {
    pub fn new() -> Self {
        let (sender, _) = broadcast::channel(BROADCAST_CAPACITY);
        Self {
            inner: Mutex::new(Inner {
                seq: 0,
                ring: VecDeque::with_capacity(RING_CAPACITY),
            }),
            sender,
        }
    }

    pub fn seq(&self) -> u64 {
        self.lock_inner().seq
    }

    /// Assign the next seq, stamp the event, append it to the ring (dropping
    /// the oldest past 500) and broadcast it. With no subscribers the send
    /// error is ignored: the ring still holds the event for replay.
    pub fn push(&self, kind: &str, data: serde_json::Value) -> Event {
        let mut guard = self.lock_inner();
        guard.seq += 1;
        let event = Event {
            seq: guard.seq,
            ts: now_iso(),
            kind: kind.to_owned(),
            data,
        };
        guard.ring.push_back(event.clone());
        while guard.ring.len() > RING_CAPACITY {
            guard.ring.pop_front();
        }
        drop(guard);
        let _ = self.sender.send(event.clone());
        event
    }

    /// Buffered events with `seq > last_id`, oldest first.
    pub fn replay_after(&self, last_id: u64) -> Vec<Event> {
        self.lock_inner()
            .ring
            .iter()
            .filter(|event| event.seq > last_id)
            .cloned()
            .collect()
    }

    pub fn subscribe(&self) -> broadcast::Receiver<Event> {
        self.sender.subscribe()
    }

    fn lock_inner(&self) -> std::sync::MutexGuard<'_, Inner> {
        self.inner.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn push_increments_seq_and_stamps_ts() {
        let bus = EventBus::new();
        assert_eq!(bus.seq(), 0);
        let first = bus.push("task.update", json!({"task": "T01"}));
        let second = bus.push("board.changed", json!({"counts": {}}));
        assert_eq!(first.seq, 1);
        assert_eq!(second.seq, 2);
        assert_eq!(bus.seq(), 2);
        assert!(!first.ts.is_empty());
        assert_eq!(first.kind, "task.update");
        assert_eq!(first.data, json!({"task": "T01"}));
        assert!(first.ts.contains('T'));
    }

    #[test]
    fn replay_after_zero_returns_everything_in_order() {
        let bus = EventBus::new();
        for index in 0..3 {
            bus.push("log.append", json!({"n": index}));
        }
        let all = bus.replay_after(0);
        assert_eq!(all.iter().map(|event| event.seq).collect::<Vec<_>>(), vec![1, 2, 3]);
        assert_eq!(all[2].data, json!({"n": 2}));
    }

    #[test]
    fn ring_keeps_only_the_latest_500_events() {
        let bus = EventBus::new();
        for _ in 0..510 {
            bus.push("board.changed", json!({}));
        }
        assert_eq!(bus.seq(), 510);
        let all = bus.replay_after(0);
        assert_eq!(all.len(), RING_CAPACITY);
        assert_eq!(all.first().map(|event| event.seq), Some(11));
        assert_eq!(all.last().map(|event| event.seq), Some(510));
    }

    #[test]
    fn replay_after_only_returns_newer_events() {
        let bus = EventBus::new();
        for _ in 0..5 {
            bus.push("run.started", json!({}));
        }
        let tail = bus.replay_after(3);
        assert_eq!(tail.iter().map(|event| event.seq).collect::<Vec<_>>(), vec![4, 5]);
        assert!(bus.replay_after(5).is_empty());
        assert!(bus.replay_after(99).is_empty());
    }

    #[tokio::test]
    async fn subscriber_receives_pushed_events() {
        let bus = EventBus::new();
        let mut rx = bus.subscribe();
        let sent = bus.push("deliverable.added", json!({"path": "out/a.txt"}));
        let received = rx.recv().await.expect("broadcast event");
        assert_eq!(received.seq, sent.seq);
        assert_eq!(received.kind, "deliverable.added");
        assert_eq!(received.data, sent.data);
    }
}
