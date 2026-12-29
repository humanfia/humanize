//! Public MQTT brokers signaling medium (MQTT 3.1.1 over TLS, QoS 1, non-retained).

use std::time::Duration;

use anyhow::{anyhow, bail};
use async_trait::async_trait;
use rumqttc::{AsyncClient, Event, Incoming, MqttOptions, QoS, TlsConfiguration, Transport};
use tokio::task::JoinSet;

use crate::p2p::dialing::trusting;
use crate::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};
use crate::p2p::signals::offer_id;

pub const BROKERS: &[(&str, u16)] = &[
    ("broker.emqx.io", 8883),
    ("broker.hivemq.com", 8883),
    ("test.mosquitto.org", 8886),
    ("broker-cn.emqx.io", 8883),
];

const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);

pub struct Mqtt {
    brokers: Vec<(String, u16)>,
    tls: bool,
}

impl Default for Mqtt {
    fn default() -> Self {
        Self {
            brokers: BROKERS.iter().map(|(h, p)| ((*h).to_owned(), *p)).collect(),
            tls: true,
        }
    }
}

impl Mqtt {
    pub fn new(brokers: Vec<(String, u16)>, tls: bool) -> Self {
        Self { brokers, tls }
    }

    fn options(&self, host: &str, port: u16) -> MqttOptions {
        let client_id = format!("hmz-{}", hex::encode(rand::random::<[u8; 8]>()));
        let mut opts = MqttOptions::new(client_id, host, port);
        opts.set_keep_alive(Duration::from_secs(60));
        opts.set_max_packet_size(256 * 1024, 256 * 1024);
        if self.tls {
            opts.set_transport(Transport::tls_with_config(TlsConfiguration::Rustls(
                trusting(),
            )));
        }
        opts
    }

    async fn serve_broker(&self, host: String, port: u16, room: [u8; 20], answer: AnswerFn) {
        let base = format!("hmz/{}", hex::encode(room));
        loop {
            let opts = self.options(&host, port);
            let (client, mut eventloop) = AsyncClient::new(opts, 64);
            if client.subscribe(&base, QoS::AtLeastOnce).await.is_err() {
                tokio::time::sleep(Duration::from_secs(5)).await;
                continue;
            }
            loop {
                match eventloop.poll().await {
                    Ok(Event::Incoming(Incoming::ConnAck(_))) => {
                        let _ = client.subscribe(&base, QoS::AtLeastOnce).await;
                    }
                    Ok(Event::Incoming(Incoming::Publish(msg))) => {
                        let payload = msg.payload.to_vec();
                        let reply_topic = format!("{base}/{}", hex::encode(offer_id(&payload)));
                        let answer_c = answer.clone();
                        let client_c = client.clone();
                        tokio::spawn(async move {
                            if let Some(blob) = answer_c(payload).await {
                                let _ = client_c
                                    .publish(reply_topic, QoS::AtLeastOnce, false, blob)
                                    .await;
                            }
                        });
                    }
                    Ok(_) => {}
                    Err(why) => {
                        tracing::debug!("mqtt: {host}:{port} error: {why}");
                        tokio::time::sleep(Duration::from_secs(5)).await;
                        break;
                    }
                }
            }
        }
    }

    async fn ask_broker(
        &self,
        host: String,
        port: u16,
        room: [u8; 20],
        offer: Vec<u8>,
        opens: OpensFn,
    ) -> anyhow::Result<Vec<u8>> {
        let base = format!("hmz/{}", hex::encode(room));
        let reply_topic = format!("{base}/{}", hex::encode(offer_id(&offer)));
        let opts = self.options(&host, port);
        let (client, mut eventloop) = AsyncClient::new(opts, 64);

        // Wait for ConnAck + SubAck within CONNECT_TIMEOUT.
        tokio::time::timeout(CONNECT_TIMEOUT, async {
            loop {
                match eventloop.poll().await {
                    Ok(Event::Incoming(Incoming::ConnAck(_))) => {
                        client
                            .subscribe(&reply_topic, QoS::AtLeastOnce)
                            .await
                            .map_err(|e| anyhow!("{host}: subscribe failed: {e}"))?;
                    }
                    Ok(Event::Incoming(Incoming::SubAck(_))) => {
                        return Ok::<(), anyhow::Error>(());
                    }
                    Ok(_) => {}
                    Err(why) => bail!("{host}: {why}"),
                }
            }
        })
        .await
        .map_err(|_| anyhow!("{host}: timed out connecting"))??;

        client
            .publish(&base, QoS::AtLeastOnce, false, offer)
            .await
            .map_err(|e| anyhow!("{host}: publish failed: {e}"))?;

        loop {
            // A broker that ends as it answers is told of by its end alone: what was read before
            // that is left in the state.
            let (events, ended) = match eventloop.poll().await {
                Ok(event) => ([event].into(), None),
                Err(why) => (std::mem::take(&mut eventloop.state.events), Some(why)),
            };
            for event in events {
                if let Event::Incoming(Incoming::Publish(msg)) = event
                    && opens(&msg.payload)
                {
                    let _ = client.disconnect().await;
                    return Ok(msg.payload.to_vec());
                }
            }
            if let Some(why) = ended {
                bail!("{host}: {why}");
            }
        }
    }
}

#[async_trait]
impl Medium for Mqtt {
    fn name(&self) -> &'static str {
        "mqtt"
    }

    async fn serve(&self, room: [u8; 20], answer: AnswerFn, _seed: SeedFn) {
        let mut set = JoinSet::new();
        for (host, port) in self.brokers.clone() {
            let brokers = vec![(host.clone(), port)];
            let tls = self.tls;
            let ans = answer.clone();
            set.spawn(async move {
                let m = Mqtt::new(brokers, tls);
                m.serve_broker(host, port, room, ans).await;
            });
        }
        while set.join_next().await.is_some() {}
    }

    async fn ask(
        &self,
        room: [u8; 20],
        offer: Vec<u8>,
        _seed: SeedFn,
        opens: OpensFn,
    ) -> anyhow::Result<Vec<u8>> {
        let mut set = JoinSet::new();
        for (host, port) in self.brokers.clone() {
            let brokers = vec![(host.clone(), port)];
            let tls = self.tls;
            let offer_c = offer.clone();
            let opens_c = opens.clone();
            set.spawn(async move {
                let m = Mqtt::new(brokers, tls);
                m.ask_broker(host, port, room, offer_c, opens_c).await
            });
        }
        let mut errors = Vec::new();
        while let Some(res) = set.join_next().await {
            match res {
                Ok(Ok(blob)) => {
                    set.abort_all();
                    return Ok(blob);
                }
                Ok(Err(e)) => errors.push(e.to_string()),
                Err(e) => errors.push(e.to_string()),
            }
        }
        bail!("No MQTT broker answered ({})", errors.join("; "))
    }
}
