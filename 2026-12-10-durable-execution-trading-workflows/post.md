# Can Durable Execution Platforms Power Trading Workflows?

**Subtitle:** Building Trade Booking with Restate

---

Earlier this year, I experimented with [streaming databases](https://tycoworks.substack.com/p/can-a-streaming-database-power-a) and [GraphQL](https://tycoworks.substack.com/p/tycostream-turn-materialize-views) to build financial markets applications. I ended up with a [live positions UI](https://github.com/tycoworks/positions-app/tree/v2) powered by [Materialize](https://materialize.com), and along the way, built [tycostream](https://github.com/tycoworks/tycostream) to turn Materialize views into real-time GraphQL APIs. This turned out to be a fast and easy combination to build with, as most of the logic is just SQL rather than code. However, this only covers calculating and displaying data, whereas real applications also need a way for users to interact with them.

User actions, like booking a trade or submitting an order, are strictly controlled in regulated industries like financial markets. For instance, you may need to check limits and approvals, log all system activity, and have a way to recover if things go wrong. Because of this, many financial markets platforms have dedicated components to run actions safely and reliably. The [Genesis Event Handler](https://docs.genesis.global/docs/develop/server-capabilities/core-business-logic-event-handler/), for example, can check preconditions, audit all changes and requests, and undo or retry actions if something fails.

These capabilities are now being offered as dedicated products, in the emerging category of '[durable execution](https://restate.dev/what-is-durable-execution)'. [Temporal](https://temporal.io) and [Restate](https://restate.dev), for example, help you build workflows that survive failures and restarts, by automatically tracking execution progress and retrying any failed steps. Both are growing across areas like payments, banking, and e-commerce, and startups across the space have raised more than $900 million in the last year alone.

This got me wondering, could a durable execution platform handle trade booking for my positions app? And how well would it fit alongside Materialize and tycostream? Let's find out.

## Scoping the Use Case

For the scope, I wanted to add the smallest set of features to the positions app that would test a durable execution platform end to end. Each trade starts as a booking request, which is checked against trade and position limits, and is then booked, rejected, or sent for approval. To keep it simple, one UI serves both the trader and the approver, so I'm approving my own trades.

1. **Entering trades.** A user can buy or sell a symbol from a ticket in the UI.
2. **Trade limits.** A limit on a trade's notional value, such as $100,000, above which a trade needs a second person's approval. The trade should expire if no one approves it within a minute.
3. **Position limits.** A limit on position size in each symbol, such as $500,000 long or short, which rejects any trade that would breach it.
4. **Trade lifecycle.** Once a trade is booked, rejected, or expired, it can no longer be changed.

![Mock-up of the UI, with a request waiting for approval](design.jpeg)

## Choosing a Durable Execution Platform

Most durable execution solutions work in a similar way. You model business logic as 'workflows' made up of 'steps', with progress recorded in a log as it executes. If a step fails, such as a process crashing or an API call timing out, the workflow can retry from that step instead of starting from scratch.

I found more than a dozen of these solutions, ranging from standalone platforms, like Temporal and Restate, to embedded libraries that work against your existing database, like DBOS. The major cloud vendors also have their own offerings, such as AWS Lambda durable functions and Azure Durable Functions, but I ruled them out as I wanted to stay cloud agnostic.

Ultimately, I went with Restate, as it would involve the least amount of new code and infrastructure. I could write the business logic as lightweight serverless functions, and let Restate handle the state and coordination around them.

| | Type | Log | Your code | License | Description |
|---|---|---|---|---|---|
| **[Temporal](https://temporal.io)** | Standalone platform | External database, such as PostgreSQL or Cassandra | Runs in separate processes that ask the server for work | MIT | One of the best-known platforms, built by the team behind Uber's [Cadence](https://cadenceworkflow.io). Workers run your code as 'activities' from configurable task queues, which you can pin to specific machines and scale independently. It's used by companies like Coinbase, ANZ, and JPMorgan Chase, and you can run it yourself or use Temporal Cloud. |
| **[Restate](https://restate.dev)** | Standalone platform | Built into the server | Called by the server, as a web service or serverless function | Business Source License, free for your own applications | A newer, low-latency platform, built by the team behind Apache Flink. Beyond workflows, its 'virtual objects' make it easy to model entities, with state persistence and concurrency control built in. It's gaining traction in finance and AI agents, and you can run it yourself or use Restate Cloud. |
| **[DBOS](https://dbos.dev)** | Embedded library | Your existing Postgres database | Runs inside your application | MIT | A database-native option, co-founded by Mike Stonebraker, the creator of Postgres. Workflows, queues, and scheduled jobs are all recorded in your application's Postgres instance, so you don't need a separate queue or scheduler. It's used by companies like Walmart, Notion, and MUFG, and you can run it yourself or add a hosted control plane for monitoring and recovery. |
| **[Skipper](https://skipper.airbnb.tech/)** | Embedded library | Your existing database, such as MySQL | Runs inside your JVM service | Apache 2.0 | The newest of the four, open-sourced by Airbnb and taking the same approach as DBOS for JVM services. It can also run a workflow as a 'saga', undoing its completed steps in reverse order if a later step fails, and has an optional module for writing durable state machines in Kotlin. It's still in pre-release, and is an open source project you run yourself. |

## Building the Backend

For this experiment, I wanted to test as much of the chosen durable execution platform as possible. My plan was to send every user action through Restate, to log each one and recover if something failed. And I'd continue to use Materialize for real-time calculations like positions and limits, with tycostream streaming everything to the UI.

![User actions flowing through Restate to Materialize, and back to the UI](architecture.png)

Next, I had to decide how to run the code for user actions, like booking or approving a trade. Restate doesn't run code itself, instead calling out to serverless functions or web services when an action is triggered. I went with serverless functions as they're quick to write and easy to operate, running them on [Floci](https://github.com/floci-io/floci), to emulate AWS Lambda. In a real setup, these might run on something like Knative on Kubernetes, to stay cloud agnostic, but an emulator was much quicker to set up.

Finally, the trades needed somewhere to live. Normally, this would be a system of record backed by a database like Postgres, feeding Materialize through change data capture. To keep things simple, I wrote the trades straight into Materialize instead.

### Trade Booking

The first job was to get basic trade booking working, before layering the position limits and approvals on top. I wanted each trade to start as a booking request, and end up as booked, rejected, or expired, depending on its limit checks and approvals. I also wanted to make sure no trade would be lost or duplicated if something went wrong.

I started by modeling trades as '[virtual objects](https://docs.restate.dev/foundations/services#virtual-object)' in Restate. Virtual objects are Restate's way of modeling business entities needing persistent state, like accounts, orders, or in this case, trades. Each object has a unique key and a single request queue, to help prevent duplicates and race conditions, such as two requests changing the same trade at once.

![A trade's states and the valid transitions between them](trade-states.png)

I then used a state machine to describe the trade lifecycle, from requested to pending to booked. State machines are a common way to manage object lifecycles, as every state and valid transition is declared up front, making the code easier to test and reason about. Restate integrates with [XState](https://stately.ai/docs/xstate), a JavaScript state machine library, making it easy to add state machines to virtual objects, and to trigger updates to Materialize with each successful state change.

In the UI, I added a trade entry ticket with Buy and Sell buttons, to send booking requests to Restate over HTTP.

### Position Limits

The next step was position limits. Any booking request that would take a symbol's net position over its limit, such as $500,000 long or short, should be 'rejected'. This should account for booked trades, as well as any that are requested or pending approval. If the position limit is reached, however, requests that would reduce the position should still pass.

![How AAPL's position limit is used up and freed again as trades change status](position-limits.png)

To implement this, I used Materialize for the calculations and Restate for the checks. When a booking request comes in, a function first writes the trade to Materialize as 'requested'. It then reads the `limit_checks` view, which works out whether the requested trade is within the amount available to buy or sell, and moves the trade on to 'booked', 'pending', or 'rejected'. As with trades, Restate has a single request queue for each symbol, which prevents race conditions such as multiple requests using the same available amount.

### Trade Limits

The last step was approvals for large trades. Any that go over the trade limit, such as $100,000, should stay 'pending' until they're approved or rejected, and become 'expired' if neither happens within one minute.

For the expiry logic, I used Restate's '[durable timers](https://docs.restate.dev/develop/ts/durable-timers)'. These are Restate's way of handling time-based logic, like delays, timeouts, or scheduled jobs, and have the same guarantees around failures and restarts as everything else on the platform. When a trade booking request is sent, a function looks up the trade limit and wait time from a rules table in Materialize, and starts a timer if it is over the limit.

![A pending trade's expiry timer in the Restate UI](restate-timer.png)

For the UI, I added a requests grid with Approve and Reject buttons, to send the decision to Restate.

## Testing It Out

The video below shows the finished app. It walks through a few small trades being booked, larger ones being approved and rejected, and a final one stopped by the position limit. You can find the code on GitHub at [tycoworks/positions-app](https://github.com/tycoworks/positions-app/tree/v3).

![](video.mov)

The repo also has a set of automated tests for failures and edge cases. For example, to check that pending trades survive a restart, one test kills Restate while a trade is waiting for approval, then approves it once Restate is back. Or, to check that a position limit is never exceeded due to race conditions, another test sends several booking requests at the same time, and makes sure any over the limit are rejected. All of the tests pass, though so far I've only run them on a single machine.

Restate's UI is also a great way to explore some of these scenarios by hand. For instance, you can pause, cancel, or restart function calls as they run, to simulate failure and recovery. You can also inspect and edit the state of virtual objects, such as a trade's current status, to help with testing, debugging, and development.

## Conclusion

I set out to test whether a durable execution platform could handle trade booking for the positions app, and the answer is yes. I built booking, position limits, and approvals in about 170 lines of TypeScript and 100 lines of SQL, without thinking about retries, recovery, or other failure handling you normally need in mission-critical applications. Restate can also integrate with whatever you already have, as it has SDKs for multiple languages and supports architectures from serverless functions to traditional microservices.

There are a couple of important caveats, though. First, this particular setup wouldn't work for ultra-low latency use cases, as things like serverless functions with database reads add tens of milliseconds to the critical path. Second, the limit check design relies on trades being written straight into Materialize. In a real setup, however, they'd be written to a central store like Postgres before being replicated to Materialize. That adds a lag between a trade being committed and it appearing in the limit calculations, leaving a window where valid trades would be rejected. Fortunately, Materialize has a [real-time recency](https://materialize.com/docs/get-started/isolation-level/#real-time-recency) setting that could solve this, which works by holding back query results until the latest changes have arrived from the upstream store.

This experiment shows that streaming databases and durable execution platforms work well together for applications like this. It's the familiar [CQRS](https://martinfowler.com/bliki/CQRS.html) split, with Restate handling the writes and Materialize the reads. It does mean my functions have to know where to write and where to read, though a single GraphQL API could probably wrap both.

If you're building trading workflows with durable execution, I'd love to hear from you. Which platform did you pick? What surprised you? Drop me a line here or at <chris@tycoworks.com>.
