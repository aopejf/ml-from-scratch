# OpenGate: a car wash chain that loses no till events when a cloud region goes down

A chain of 27 car washes runs its membership gates and its till reporting through one cloud region. This project
is the design for running them across two Azure regions, and the parts of the build that need no cloud account:
the rule that keeps every till event safe through a failover, a rehearsal of losing a region, a web service
around the rule, the same failure played on two real PostgreSQL servers, and the Terraform and workflow drafts
for the Azure side.

> **All the data is made up, and nothing here has run on Azure yet.** The chain, its sites, members and number
> plates are invented. Everything in this folder ran on one computer. The Terraform passes `terraform validate`
> and its own plan-only tests, and has never been applied. The workflows are drafts that have never run.
> Everything still owed is listed under "Not done yet".

**[The site's queue](outbox.py)** &nbsp;|&nbsp; **[The cloud's receiver](store.py)** &nbsp;|&nbsp;
**[The rehearsal](failover.py)** &nbsp;|&nbsp; **[Its results](failover_results.json)** &nbsp;|&nbsp;
**[The web service](api.py)** &nbsp;|&nbsp; **[The drill on real parts](drill.py)** &nbsp;|&nbsp;
**[The Terraform](infra)**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="result_dark.png">
  <img src="result.png" alt="Events waiting at the sites through a region failure, and events lost with and without the sites keeping what was acknowledged">
</picture>

## The problem

A camera at each gate reads a number plate, and the gate has to answer before the driver notices a wait: open,
ask the driver to pay, or send them to the attendant. Each site's tills and equipment also report to head
office, where the six checks from [project 14](../14_revenue_protection_sql) look for money going missing.

When the one region behind all of this fails on a Saturday at noon, the gates stop getting answers. The till
events from the last few seconds before the failure are a second problem. The cloud told each site it had them,
and the only database that held them is gone. The checks that look for missing cash are now short of
rows, and nothing reports it.

The sizes are invented and set in [`chain.py`](chain.py):

- 27 sites and 60,000 members.
- 40 devices at each site report every 5 seconds. That is 216 readings a second and 18.7 million a day.
- 17,550 washes on a busy Saturday, 1,773 of them in the busiest hour.

## The rule

A site may send an event many times. The cloud applies it once, in order.

1. The site numbers its events 1, 2, 3 and writes each one to its own queue before sending it
   ([`outbox.py`](outbox.py)). If the cloud cannot be reached, the events wait there. The queue is a SQLite file
   on the site's disk. In the rehearsal below it is held in memory, and in the drill further down it is a file.
2. The cloud keeps one number for each site: the last event it holds. It saves that number in the same database
   transaction as the events it counts ([`receive` in `store.py`](store.py)). If a batch fails half way, the
   database keeps neither the events nor the number.
3. The cloud answers every batch with that number, and the site believes it even when it is lower than the last
   answer. After a failover the new region answers with a lower number, and the site sends the difference again.
   A site with nothing to send still asks, so a quiet site hears about the change too.
4. So a site keeps events after they are acknowledged, the last 5,000 by default. If the cloud asks for an
   event the site no longer has, the receiver writes the missing range to a `gaps` table, so a loss shows up
   as rows someone can count.
5. If the cloud holds more events than a queue has ever numbered, the site's disk was replaced and its numbering
   began again. The queue stops with an error, because the cloud would take its new events for old ones and
   skip them.

## What the rehearsal found

[`failover.py`](failover.py) plays 15 minutes of Saturday peak. Region A takes every write and copies it to
region B five seconds later, the way a database replica lags its primary. At minute five region A stops. A
health probe checks every 10 seconds and gives up after three failures, then region B needs 60 seconds to be
promoted before it takes writes. Those delays are inputs to the rehearsal. On Azure they are what a real drill
would measure.

I ran it twice, with the same events and the same failure:

| | Sites keep the last 5,000 acknowledged events | Sites forget an event once it is acknowledged |
|---|---|---|
| Events sent by the 27 sites | 194,863 | 194,863 |
| Events region A held and never copied to B | 1,088 | 1,088 |
| Events the sites sent again after the switch | 1,088 | 0 |
| Events missing from region B at the end | 0 | 1,088 |
| Events applied twice | 0 | 0 |

The bottom three rows are the test: nothing lost, nothing doubled, and the sites sending again the 1,088
events that region A took and never copied. The 1,088 itself is five seconds of traffic, so it
follows from the lag I set.

The timings follow from the settings too. The outage was noticed after 20 seconds and region B took writes after
80: three failed probes 10 seconds apart, then the 60 second promotion. By then the sites were holding 17,311
events, which is 80 seconds of traffic. With the cloud taking 1,000 events a second, every site had caught up
103 seconds after the failure.

The rehearsal also showed two things the rule does not cover.

- Gates got no answer for the 20 seconds before the probe gave up on region A. At this traffic that is about
  10 cars. This run was lucky and had 2 of the 463 cars arrive in those seconds. After that, region B answered
  from its copy while it was still being promoted. A gate needs a copy of the member list at the site to fall
  back on, and that is not built.
- New members are signed up at head office, which writes straight to the database with no queue behind it. 3
  sign-ups were refused during the 80 seconds, and any sign-up in the five seconds before the failure would have
  been lost for good. At 120 sign-ups an hour that is 0.17 of a sign-up per outage, and this run lost none. A
  test that signs up one member a second with a 7 second lag loses exactly seven. Sign-ups should go through the
  same kind of queue as the tills.

### The six till checks, run while the data arrives

Project 14 reads four months of till data at the end and finds six planted leaks. Its chain has six sites,
smaller than the 27 the rehearsal plays. [`replay.py`](replay.py) sends the same 264,298 rows (till
transactions, card charges and bank deposits) through the queues in the order they happened and runs the same
SQL views at the end of each day. The sites, staff, schedule and member list are loaded before the stream
starts. Project 14 gives charges and deposits a date and no time, so the replay sends each charge at 06:00 and
each deposit at 10:00 the next morning. Those two times are my choice. `store.py` loads `checks.sql` from project
14's folder, so each check has one definition.

The stream raised 231 alerts. They are the same 231 rows project 14 flags, and on this data no alert was raised
for a row that later stopped being flagged. That can happen on other data: a member one month behind whose next
charge fails is flagged until a retry goes through.

Running the checks every day also shows how soon each leak could have been caught:

| Planted leak | Day of the first alert, out of 120 |
|---|---|
| Cash missing from the nightly deposit | 3 |
| Sales on a login that was not on shift | 6 |
| Free washes | 8 |
| Refunds that do not hold up | 13 |
| One membership washing several cars | 13 |
| Members whose card keeps failing | 62 |

Day 62 is the earliest the last rule can fire. The planted cards start failing in July at the earliest, the
rule needs two unpaid months in a row, and the second one is charged on 1 August. A first alert is the day a
rule first fired, which can be well before anyone has enough evidence to act.

### The gate's answer

[`gate.py`](gate.py) answers with two small queries over three indexes: plate to member, the member's record,
and that member's card charges. It draws the line where project 14's unpaid member check draws it, at two
unpaid months in a row. Against 60,000 members and 20,000 plates, one in five of them belonging to no member,
it opened for 14,831, asked 4,875 to pay and sent 294 to the attendant. Each answer took about a hundredth of a
millisecond on this computer. That is the database question alone, inside one program, against a database held
in memory. A real gate adds the network, the sign-in check and a web server,
and none of those has been measured.

## The web service

[`api.py`](api.py) puts the rule behind five addresses: two health checks, a site's batch of events, the gate's
question and the alerts. It runs on SQLite for the tests and on PostgreSQL ([`pg_store.py`](pg_store.py)) for
the drill below and for Azure. Moving to PostgreSQL changed two things.

- Several copies of the service can share one database, so the receiver locks a site's checkpoint row before
  it reads it. One test holds that lock by hand and checks that a second copy given the same batch waits for
  it. Another has four connections race to deliver one site's events.
- A replica refuses writes until it is promoted. The service answers 503 and the site's queue treats that
  like a network failure: it keeps the events and tries again.

The service checks who is calling, and a site may send only its own events. It refuses a batch over 1,000
events or 1 MB, and a request that does not state its length, because the size limit cannot be applied to a
body sent in pieces. It can be told to answer only requests that carry its own Front Door's header. The two
health checks are open to anyone, because Azure's own probes do not come through Front Door.

The service tells "not now" from "never". A database that is away or still a replica gets a 503, and the
queue tries again. An event the database could never store gets a 422, and the queue stops and reports it: a
date that does not exist, a number too large for the column, a zero character in the text. The first version
answered 503 to those as well, so one bad event would have been sent again for ever with every later event
stuck behind it. The site's sender also waits and tries again on a 429, which is what Front Door's rate limit
answers. An outside review found all of this, and the chunked request that skipped the size limit.

One of the two health checks, `/healthz`, asks the database and names the region. Front Door and the
container's readiness probe use it. The other, `/livez`, asks nothing. The platform uses it to decide whether
to restart a copy, so a database outage does not restart every copy over and over.

The container runs as an ordinary user and holds five files. It has no SQLite tables in it, so it needs a
PostgreSQL address to start work. SQLite is for the tests and for running from a copy of this repository.

Three things stayed behind. The six checks have not been moved to PostgreSQL, so `GET /alerts` answers 501
there. The sign-in is still the stand-in token from `gate.py`, and nothing checks an Entra ID token yet. The
code that asks Azure for a short-lived database token in place of a password follows Microsoft's documented
request, and has only been tested against a stand-in for that endpoint.

## The same failure on real parts

The rehearsal above runs on a simulated clock with delays I typed in. [`drill.py`](drill.py) plays the same
story on real parts, still on one computer. Docker runs two PostgreSQL 17 servers, the second a streaming
replica of the first, with a copy of the web service in front of each. The 27 site queues are SQLite files on
disk. Each site sends over HTTP on a real clock for two minutes at Saturday's rate, about 216 events a second.
At second 40 the drill kills region A's database and service. A probe every 10 seconds gives up after three
failures, the drill promotes region B's replica, and the sites carry on against region B. Then the drill
counts the rows region B holds.

Two servers on one laptop are milliseconds apart, and two regions are not. So two of the three runs cut the
replica off from region A five seconds before the failure, to stand in for that distance. The third leaves
PostgreSQL's replication alone.

| | Replica cut off 5 s early, sites keep 5,000 | Replica cut off 5 s early, sites keep nothing | Replication left alone, sites keep nothing |
|---|---|---|---|
| Events sent by the 27 sites in the drill | 25,977 | 25,977 | 25,977 |
| Events region B was missing when it took over | 1,292 | 1,260 | 0 |
| Events the sites sent again | 1,292 | 0 | 0 |
| Events missing from region B when the drill ended | 0 | 1,260 | 0 |
| Events applied twice in the drill | 0 | 0 | 0 |
| Seconds until the probe gave up on region A | 21.1 | 21.4 | 30.4 |
| Seconds PostgreSQL took to promote the replica | 0.11 | 0.22 | 2.11 |
| Seconds until region B took writes | 21.2 | 21.6 | 32.5 |
| Gate lookups with no answer, out of 57 | 5 | 4 | 14 |

In the first column the rule holds on real parts. Region B came up 1,292 events short, the sites sent those
1,292 again, and when the drill ended nothing was missing and nothing was doubled. The second column is the
same failure without the rule's fourth step: 1,260 events are gone, and the `gaps` table says so. The lost
count is that table's own total. The drill checks it against the rows in region B's `events` table: events
sent must equal rows held plus events lost. That table has no unique key on purpose, so an event applied
twice would be sitting there to be counted.

Read the third column with care. With replication left alone the replica already had everything, so nothing
was lost even though the sites kept nothing. That is two servers sharing one laptop, and it says nothing about
a replica in another region.

What the times mean:

- The probe is this script. It checks every 10 seconds and gives up after three failures, so it notices an
  outage 20 to 30 seconds in, depending on where the failure lands between two probes. On Azure the probe is
  Front Door's, and the Terraform sets it to every 30 seconds.
- The seconds in the table are counted from the moment Docker reported region A's containers stopped, which
  is a little after they really stopped.
- Promotion here is one SQL call, `pg_promote`, and took between 0.11 and 2.11 seconds. I do not know why the
  third run took two seconds. My guess is that its replica was still connected to the server that had just
  died, where the other two had been cut off already. The drill does not test that guess. On Azure promotion
  is a management operation on a managed server, and Microsoft's documentation gives no usual time for it.
- 1,292 events is about six seconds of traffic, and I set five. I take the sixth to be the time Docker needed
  to stop the containers, which the drill does not time.
- Gates got no answer until the probe gave up, the same hole the rehearsal found.

## The Azure design

This is the plan for the cloud side. None of it is deployed.

| Azure category | Service | What it does here |
|---|---|---|
| Containers | Container Apps, Container Registry | Run the gate service and the stream worker in both regions, scaling to zero when idle |
| Analytics | Event Hubs | Takes the till and equipment events from the sites |
| Databases | Azure Database for PostgreSQL, with a read replica in the second region | Members, tills, checkpoints and alerts. The replica is region B in the rehearsal |
| Storage | Blob Storage with lifecycle rules | Raw events, moved to cheaper tiers as they age |
| Networking | Front Door, virtual networks, Private Link | One address for the gates, health probes that move traffic between regions, and no database on the public internet |
| Management and governance | Monitor, Policy, Cost Management | Alerts, rules on what may be created, and budgets |
| Security and identity | Entra ID, managed identities, Key Vault | Covered below |

The first plan also had Chaos Studio for the region-off drill and Defender for Cloud. Both are left out to
keep the bill down. The drill is a workflow that turns region A off by hand.

Security, and the reason for each choice:

- Entra ID roles for site managers, regional managers and head office, because a site manager should see one
  site's alerts and no other's. [`gate.py`](gate.py) already applies that rule to a token it signs itself. That
  token is a stand-in with one shared key and no key rotation, audience check or way to withdraw it. Entra's
  tokens have all of those.
- Managed identities for every service, so there is no database password to leak.
- Key Vault with purge protection for the few secrets left, so a deleted secret can be recovered.
- Private endpoints for the database, Event Hubs and storage, so they have no public address to attack.
- Rate limits at Front Door's firewall, because a gate address that anyone can call is an easy thing to flood.
- Azure Policy to refuse resources outside the two regions or without tags, so a mistake cannot create a
  surprise bill somewhere else.
- GitHub signs in to Azure with a short-lived token (OIDC), so the repository stores no cloud key.

Tools: Terraform for every resource, with remote state and `terraform test`. GitHub Actions to plan on a pull
request, apply on merge after an approval, and tear the test environment down every night. Python for the
services and Docker to package them.

### The Terraform and the workflows

[`infra/`](infra) is that design as Terraform, with one module used once for each region. `terraform validate`
passes. 18 plan-only tests run against a made-up provider and check the wiring: no database has a public
address or a password sign-in, the replica is in region B and follows the primary, Front Door prefers region A,
the vault keeps deleted secrets, the budget warns at 50%, 80% and 100%, and GitHub signs in with no stored key.
Those tests read the code and ask Azure nothing. A log category with the wrong name, or a setting Azure refuses
on a replica, would first show up on a real apply.

[`workflows/`](workflows) holds four GitHub Actions drafts: check and plan on a pull request, deploy on merge
behind an approval, a nightly teardown of everything billed by the hour, and the failover drill. The drill
turns region A's service off, promotes the replica with `az postgres flexible-server replica promote`, and
times Front Door. The drafts sit outside `.github/workflows` so GitHub does not run them, and none has run.

Writing these turned up gaps I had not seen in the design table:

- The database has no public address, so GitHub cannot reach it to make the tables and the two database roles
  the services sign in as. That needs a job inside the network, and it is not built. Until it is, a deployed
  service would answer 503.
- The registry and the vault live in region A. If region A is gone and region B has scaled to zero, B may not
  be able to fetch its image or its signing key. Until both are copied to region B, the failover is weaker
  than the table suggests.
- The containers have a public address, because Front Door's Standard tier cannot reach a private one. The
  service refuses a request without the header Front Door adds, except on the two health checks. That
  header's value is an identifier and not a secret: it is in the Terraform's outputs and Azure shows it in
  the portal. Someone who learned it could call a region directly and skip the rate limit. The token check
  still applies to them.
- The gate service scales to zero when idle, to keep the bill down. A gate that has to answer before a driver
  notices cannot wait for a container to start, so a real chain would keep at least one copy running in each
  region and pay for it. The probes may also keep a copy awake, which I have not measured.
- One identity does everything the workflows do. It can create and delete resources across the subscription,
  hand out roles and change policy, and the plan, the deploy and the teardown all sign in as it. A real setup
  would give the plan a read-only identity and keep the powerful one behind the approval.
- Event Hubs is private, so a site cannot reach it. The service writes straight to PostgreSQL, as in the
  drill, and the Event Hubs the Terraform creates has nothing sending to it.
- A person has to do the first deployment in four steps, because the Terraform creates the identity the
  workflows sign in as. [`workflows/deploy.yml`](workflows/deploy.yml) lists the steps.
- The Terraform has no Application Insights, no container for the stream worker and no Entra ID roles.

Azure does not promote a database replica by itself when a region fails. Front Door moves the traffic, and the
drill's workflow has to promote the replica. The 60 seconds in the rehearsal stands for that step.

Cost: the plan is to finish everything that can be built locally first, then do the Azure work inside the free
account's $200 of credit, with the nightly teardown and budget alerts at 50%, 80% and 100%. Microsoft's list
prices for East US 2, read from its retail price list (prices.azure.com) on 3 December 2026:

| Service | List price |
|---|---|
| Front Door Standard | $35 a month |
| Event Hubs Standard | $0.03 an hour for one throughput unit, and $0.028 per million events |
| PostgreSQL, General Purpose with 2 cores | $0.178 an hour for each server, and the design has two |
| Container Registry Basic | $0.167 a day |
| Log Analytics | First 5 GB a month free, then $2.76 a GB |

The database is the expensive part. Microsoft's documentation says read replicas need the General Purpose
tier, and the cheaper burstable tier ($0.017 an hour) cannot have one. Two General Purpose servers left running
all month would cost about $260, so the teardown matters most for them. The real bill is one of the things not
yet measured.

## Not done yet

- Nothing is deployed. The Terraform has never been applied and the workflows have never run.
- The tables and the database roles on Azure, which need a job inside the network.
- The region-off drill on Azure. Until it has run, the recovery times on this page come from a simulated clock
  and from one laptop, and say nothing about how fast Azure fails over.
- The real bill.
- Entra ID sign-in, the six checks on PostgreSQL, and the stream worker.
- A queue for sign-ups, and a member list at each site for the gate to fall back on.
- In the rehearsal and the drill the receiver sits right behind the site's send. With Event Hubs between
  them, a site learns later what the database holds and has to track "sent" and "acknowledged" separately.

## Checked

`tests/test_opengate.py` has 55 tests.

- The rule on a few events, by hand: an event sent twice is applied once, a batch that skips ahead is refused,
  a batch that fails half way leaves nothing behind, and a range the site can no longer send is written down
  as lost. A quiet site hears that a new region holds less, and a queue whose numbering began again stops.
- Random failures. Eight runs with different seeds have a cloud that is down a third of the time, saves a batch
  and loses the reply, takes only part of a batch, or gets the same batch twice. Every event must arrive once
  and in order. Four more runs swap the region at a random moment for one that is several batches behind.
- A second opinion on the checks. The stream is replayed with a three day outage and one batch in four
  delivered twice, and each of the six checks must flag the rows project 14's own run flags. With nothing
  planted, the stream raises no alerts.
- The gate. Cases small enough to check by hand, agreement with project 14's count of unpaid months for every
  member of a small chain, and a look at the database's plan for the gate's two queries to confirm neither
  reads a whole table.
- Who sees what. A site manager is refused another site's alerts, and a token that was edited, signed with
  another key or used late is refused.
- The failover. Sites that keep their events lose none. Sites that keep nothing lose the events region A never
  copied, and no others. The outage is noticed on the probe the arithmetic says it should be, and over six runs
  the gates left unanswered average the 10 or so the traffic predicts.
- The figures on this page are compared with the saved results, and the saved rehearsal is compared with a
  fresh run.

`tests/test_opengate_service.py` has 47 more, for the parts added around the rule.

- The rule over HTTP. A batch sent twice is applied once. A real queue file sends through a network that
  drops requests and replies, with three seeds. A region switch loses nothing when the site keeps its events
  and loses the 12 it forgot when it keeps none.
- Refusals. No token, a bad token, another site's events, a batch that is too long or too large, a request
  with no stated length, and a request that skipped the front door are each turned away with the right
  status. A refused site hears about it and keeps its events.
- Never against not now. A date that does not exist, a number too large and a zero character each get a 422
  on SQLite and on PostgreSQL, and the refusal costs no database connection. A 408, 425, 429 or any 5xx
  leaves the events in the queue, and the queue drains when the service answers again.
- PostgreSQL against SQLite. 150 messy batches get the same answer from both, a batch that fails part way
  leaves nothing behind, a second copy of the service waits for the first to finish a site's batch, and the
  gate answers the same for 1,502 members. These run against a PostgreSQL 17 server the tests start in Docker
  and delete afterwards.
- A replica. The service answers 503, the queue waits, and after promotion the queue drains.
- The health checks. `/livez` answers while the database is away and `/healthz` does not, and the Terraform
  points the restart probe at the first and the readiness probe at the second.
- The files. The container runs as an ordinary user and the compose file holds no password. The three
  packages the container installs by name are pinned to one version each. Their own dependencies and the base
  image's tag are not. The Terraform passes its own 18 tests and gives the container exactly the settings the
  service reads, and each workflow draft asks Terraform only for outputs that exist.
- The drill's figures on this page are compared with `drill_results.json`.

The repository's automatic run installs none of FastAPI, the PostgreSQL driver, Docker or Terraform. There it
runs only the tests that read saved files and skips the rest. The others ran on this computer.

[`break_it.py`](break_it.py) breaks the project on purpose 62 times, one change at a time in a temporary copy,
and runs the tests after each. 25 breaks are in the rule: a receiver that takes a batch that skips ahead, a
checkpoint that never moves, a site that forgets what it was told to keep, a gate that opens for a cancelled
member, an expired token accepted, a new region that takes writes before it is promoted. The other 37 are in
the parts around it: a PostgreSQL receiver that does not lock the checkpoint, a replica's refusal answered as
success, a site allowed to send another site's events, a container that runs as root, a teardown that deletes
the identity it signs in as, a workflow given a stored client secret. 13 of those 37 undo the fixes
that followed the outside review: a request that hides its length, a date that does not exist, a rate-limit
answer taken for a refusal, a restart check that asks the database. The tests failed all 62 times. In one of
them they hang, and the script counts that as caught. The run took about 13 minutes on this computer and needs
Docker, so it is not part of the automatic run.

The four-month replay takes over a minute, so the tests replay a smaller chain. The figures in the table of
first alerts come from one full run saved in `replay_results.json`.

## Run it

```powershell
python failover.py
```

```powershell
python replay.py
```

```powershell
python chart.py
```

```powershell
python -m pytest tests/test_opengate.py
```

Run the first three from this folder and the last from the top of the repository. These use SQLite, which
comes with Python, so there is nothing to install beyond the packages in the main README.

The service, the drill and their tests need more: three Python packages for the service, two for the tests,
Docker for the drill and the PostgreSQL tests, and Terraform 1.11 or later for `infra/`. From this folder:

```powershell
pip install -r requirements.txt httpx pyyaml
```

```powershell
python drill.py
```

```powershell
terraform -chdir=infra init -backend=false
```

```powershell
terraform -chdir=infra test
```

```powershell
python break_it.py
```

And from the top of the repository:

```powershell
python -m pytest tests/test_opengate_service.py
```

The drill takes about eight minutes and needs Docker running. It makes a new database password for each run
and deletes its containers when it finishes.

## Files

- `outbox.py`: the site's queue. It numbers events, keeps them on disk and sends them again when asked.
- `store.py`: one region's database and the receiver that applies each event once.
- `stream_checks.py`: runs project 14's six checks on the stream and raises each alert once.
- `gate.py`: the gate's decision, who may see which alerts, and a signed token that stands in for a sign-in.
- `chain.py`: the made-up chain.
- `replay.py`, `replay_results.json`: project 14's four months as a stream, and when each leak was caught.
- `failover.py`, `failover_results.json`: the rehearsal and what it measured.
- `chart.py`: draws `result.png` from the rehearsal's results.
- `api.py`: the web service.
- `pg_store.py`: the receiver and the gate's two queries on PostgreSQL, and the request for a database token.
- `sender.py`: how a site's queue sends a batch over HTTP.
- `Dockerfile`, `.dockerignore`, `requirements.txt`: the service's container.
- `compose.yaml`: two PostgreSQL servers and two copies of the service, for the drill.
- `drill.py`, `drill_results.json`: the failure on real parts and what it measured.
- `infra/`: the Terraform and its tests.
- `workflows/`: the four GitHub Actions drafts.
- `break_it.py`: the 62 deliberate breaks.

## Limits

- The rehearsal tests the rule and tells me nothing about Azure. A simulated clock cannot show a slow DNS
  change, a probe that flaps, or a replica that falls minutes behind under load.
- The drill has real parts on one laptop. Its two servers share that computer, so the network between them
  never fails or slows, and the five second gap is a number I set. It shows the rule holds on PostgreSQL over
  HTTP. It cannot show how far behind a replica in another region runs.
- The drill's queue files use SQLite's write-ahead log with `synchronous = NORMAL`. A power cut can lose the
  last moments of writes at that setting. `FULL` would not, and would be slower.
- The Terraform's tests check the code against itself. Nobody has compared it with a real subscription.
- The workflow drafts pin each action to a major version. Before real use each should be pinned to a commit.
- I wrote both the failure and the code that survives it. Real outages are partial: a region that answers
  slowly, or accepts writes and loses them. The rehearsal has one clean stop.
- A site is trusted to number its events correctly and to keep its disk. A site computer that dies with unsent
  events loses them, and nothing here would know. A replaced queue stops with an error and waits for a person.
  Carrying on safely would need each queue to send an identity along with its numbers, which is not built.
- The site queues in the rehearsal and the replay are held in memory. One test closes a queue file and opens it
  again. Nothing kills a site half way through a write, so crash safety rests on SQLite and is not shown here.
- `events lost` is read from the `gaps` table, the system's own count. The rehearsal checks it against the
  number of events the sites sent and the number region B holds.
- The 5,000 events a site keeps are about ten minutes of its traffic, against a 5 second lag in the
  rehearsal. A real replica can fall further behind under load, and the right number depends on a lag nobody
  has measured yet.
- Checks run at the end of each day in the replay, so a sale rung up off shift at 9 in the morning waits until
  midnight to be flagged. Running the checks after every batch would be sooner and would cost more. That
  trade has not been tried.
- The chain, its traffic and its leaks are invented, so the numbers show only that the parts agree with each
  other.
