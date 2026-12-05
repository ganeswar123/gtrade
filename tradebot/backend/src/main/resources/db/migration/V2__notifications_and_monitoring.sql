create table alert_delivery (
    id varchar(36) primary key,
    alert_id varchar(36) not null references alert_event(id),
    channel varchar(20) not null,
    status varchar(20) not null,
    attempts integer not null default 0,
    next_attempt_at timestamp with time zone not null,
    last_error varchar(300),
    unique(alert_id, channel)
);
create index alert_delivery_due_idx on alert_delivery(status, next_attempt_at);
alter table broker_account add column monitoring_enabled boolean not null default false;
create table portfolio_snapshot (
    account_id varchar(36) primary key references broker_account(id),
    snapshot_json text not null,
    fetched_at timestamp with time zone not null
);
