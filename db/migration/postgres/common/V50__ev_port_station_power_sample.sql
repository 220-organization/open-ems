-- Per-port EV charging power (W) in 5-minute UTC buckets for plant hourly EV bars.

CREATE TABLE ev_port_station_power_sample (
    station_number VARCHAR(32) NOT NULL,
    bucket_start TIMESTAMPTZ NOT NULL,
    power_w DOUBLE PRECISION,
    created_on TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (station_number, bucket_start)
);

CREATE INDEX idx_ev_port_station_power_sample_time
    ON ev_port_station_power_sample (bucket_start DESC);
