create table broker_account (
    id varchar(36) primary key,
    name varchar(100) not null,
    broker varchar(20) not null check (broker in ('ZERODHA', 'DHAN')),
    client_id varchar(100) not null,
    api_key varchar(200),
    api_secret text,
    access_token text,
    token_expires_at timestamp with time zone,
    created_at timestamp with time zone not null,
    unique (broker, client_id)
);
create table historical_dataset (
    id varchar(36) primary key,
    account_id varchar(36) not null references broker_account(id),
    label varchar(200) not null,
    instrument_id varchar(100) not null,
    segment varchar(30) not null,
    interval_minutes integer not null,
    start_at timestamp with time zone not null,
    end_at timestamp with time zone not null,
    checksum varchar(64) not null,
    bar_count integer not null,
    metadata text not null,
    candles text not null,
    created_at timestamp with time zone not null
);
create table research_job (
    id varchar(36) primary key,
    kind varchar(30) not null,
    status varchar(30) not null,
    dataset_id varchar(36) not null references historical_dataset(id),
    request_json text not null,
    result_json text,
    error_message varchar(500),
    cancel_requested boolean not null default false,
    created_at timestamp with time zone not null,
    updated_at timestamp with time zone not null
);
create index research_job_status_idx on research_job(status, created_at);
create table alert_event (
    id varchar(36) primary key,
    severity varchar(20) not null,
    title varchar(200) not null,
    detail varchar(1000) not null,
    created_at timestamp with time zone not null
);
create table strategy_definition (
    id varchar(36) primary key,
    name varchar(100) not null,
    version integer not null,
    specification text not null,
    created_at timestamp with time zone not null
);
create table execution_intent (
    id varchar(36) primary key,
    logical_key varchar(200) not null unique,
    account_id varchar(36) not null references broker_account(id),
    strategy_id varchar(36) references strategy_definition(id),
    instrument_id varchar(100) not null,
    side varchar(4) not null check (side in ('BUY', 'SELL')),
    quantity integer not null check (quantity > 0),
    limit_price numeric(24,8) not null check (limit_price > 0),
    status varchar(30) not null,
    broker_order_id varchar(100),
    created_at timestamp with time zone not null
);
create table execution_fill (
    id varchar(36) primary key,
    account_id varchar(36) not null references broker_account(id),
    intent_id varchar(36) references execution_intent(id),
    broker_fill_id varchar(100) not null,
    strategy_id varchar(36) references strategy_definition(id),
    instrument_id varchar(100) not null,
    product varchar(30) not null,
    side varchar(4) not null check (side in ('BUY', 'SELL')),
    quantity integer not null check (quantity > 0),
    price numeric(24,8) not null check (price > 0),
    charges numeric(24,8) not null,
    traded_at timestamp with time zone not null,
    unique(account_id, broker_fill_id)
);
