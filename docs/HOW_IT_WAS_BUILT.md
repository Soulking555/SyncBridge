# How SyncBridge Was Built, in Simple Terms

This guide explains each step taken so far and why. You don't need programming experience to follow it. It is updated after every milestone.

**Progress:** planning and the first six building milestones are finished. Four milestones are still to come.

## What is SyncBridge?

Think of an online shop. Behind it are several separate systems:

- one knows the **customers**
- one knows the **orders**
- one takes the **payments**
- one counts the **stock** in the warehouse

These systems don't naturally talk to each other. If one stops working halfway through an order, a customer could pay for something that never ships.

SyncBridge is the **coordinator** between them. When an order arrives, it makes sure each system does its part, in the right order. Trying again and undoing things when something goes wrong come in the next milestone.

No real money is involved. Payments are pretend.

## Step 1: Plan before building (Milestone 0)

Before writing any code, we wrote down what we were going to build, like drawing plans before building a house.

1. **Listed what the system must do**, such as "never sell more stock than we have".
2. **Split it into parts.** Each part has one job and its own private database.
3. **Planned what can go wrong.** For example: what if the same message arrives twice?
4. **Wrote down each big decision and the reason for it.**
5. **Divided the work into small milestones**, so each can be finished and checked before the next begins.

The owner approved the plan before any code was written.

## Step 2: Lay the foundation (Milestone 1)

Next came the things every part needs, like a house's foundation, water and electricity.

1. **Moved the project folder.** It was inside OneDrive, which can interfere with files while programs use them. It now lives in `C:\dev\SyncBridge`.
2. **Set up Git.** Git keeps a history of every saved change, so we can see what changed or go back.
3. **Set up Docker.** Docker runs each program in its own sealed box, called a *container*. One command starts them all:

   | Program | Its job, in simple terms |
   |---|---|
   | MongoDB | A filing cabinet for customers and orders |
   | PostgreSQL | A strict ledger for stock, payments and activity |
   | RabbitMQ | A post office that holds messages until they are collected |
   | Redis | A notepad for things worth remembering briefly |

4. **Gave each part its own key.** The customer part cannot open the stock database, and so on.
5. **Created passwords safely.** A small script makes long random passwords and keeps them in a file called `.env`. Git is told to ignore that file, so it stays off GitHub.
6. **Built a shared toolbox.** Every part needs to write logs, report errors and check who is calling. We wrote that once, for all of them to use.
7. **Added automatic checks.** Each time code is uploaded, GitHub runs all the tests and looks for leaked passwords.

## Step 3: Build the Customer Service (Milestone 2)

This is the first real part of the shop. It can:

- add a customer
- find one customer, or list them all
- change a customer's details
- remember each customer's confirmed orders, and add up how many there are and how much was spent

**How we built it:**

1. **Wrote the tests first.** A test is a small program that checks another program. We ran them before building the service and they failed, as they should, because there was nothing to test yet.
2. **Wrote the service** until the tests passed.
3. **Organised it in three layers**, like a restaurant:
   - the *waiter* takes requests and returns answers
   - the *chef* knows the rules
   - the *storekeeper* puts things away and fetches them
4. **Put it in a container**, so it starts along with everything else.
5. **Broke it on purpose.** In a temporary copy we damaged some of the rules, and the tests noticed. That shows those tests really work.
6. **Switched off its database while it was running.** It replied "temporarily unavailable" instead of crashing, and recovered by itself when the database came back.

**Rules it follows:**

| Rule | Why |
|---|---|
| Two customers can't share an email, even with different capital letters | Otherwise one person could end up with two accounts |
| Saving the same order twice counts it once | Messages sometimes arrive twice, and totals must stay right |
| Every caller needs a key, and each key allows only certain actions | For example, only the coordinator may record orders |
| Names and emails are kept out of the logs | Logs are often read by many people and tools |

## Step 4: Build the Inventory Service (Milestone 3)

This is the warehouse keeper. It can:

- add products with a price, and change their details
- add stock when a delivery arrives, or correct a wrong count
- show the history of every change, like a bank statement for stock
- take the items of an order off the shelf

Prices are in Indian rupees. The system counts in **paise**, so ₹499.00 is saved as 49900. Whole numbers avoid the tiny rounding mistakes computers make with decimals.

**Rules it follows:**

| Rule | Why |
|---|---|
| Never sell more than we have, even if many orders arrive at the same moment | Otherwise a customer pays for something we don't have |
| Take all the items of an order, or none | Nobody wants half an order |
| Taking the same order twice only counts once | Messages sometimes arrive twice |
| If the answer was "not enough stock", it stays that way for that order | The customer may already be getting a refund, even if new stock arrives later |

**How does it avoid selling the last item twice?** Imagine one key to the storeroom. Whoever arrives first takes the key, checks the shelf, takes the item and returns the key. The next person then sees an empty shelf and is told "sorry".

**How we built it:**

1. **Changed the currency** from US dollars to Indian rupees everywhere, as the owner decided.
2. **Wrote the tests first**, and saw them fail.
3. **Built the service** in the same three layers as before: waiter, chef and storekeeper.
4. **Added "migrations".** These are numbered instructions for building and changing the database tables, so every computer ends up with the same ones.
5. **Made 12 orders fight over one last item.** Exactly one got it, every time.
6. **Broke the rules on purpose again.** One test turned out to be too easy to pass, so we made it stricter.
7. **Switched off its database, then switched it back on.** It recovered by itself and lost nothing.

## Step 5: Build the Order Service (Milestone 4)

This is the order desk. When someone orders, it:

1. asks the Customer Service whether the customer exists
2. asks the Inventory Service for the products and their prices
3. adds up the total itself
4. saves the order
5. sends a message saying "a new order has arrived"

**Rules it follows:**

| Rule | Why |
|---|---|
| The buyer can't send a price | Otherwise someone could order a keyboard for ₹1 |
| Sending the same order twice creates only one | People double-click, and programs try again |
| An order moves only along allowed steps: waiting, paid, confirmed, or cancelled | A cancelled order must not suddenly become paid |
| An accepted order's message is never lost | Otherwise nobody would process that order |

**How does it avoid losing a message?** The order and its message are saved together, like a letter stapled to the order form. A helper takes each letter to the post office (RabbitMQ) and ticks it off only when the post office confirms it has it. If the post office is closed, the letter stays stapled to the form and the helper tries again every few seconds.

**What is the notepad (Redis) for?** The desk writes down customers and prices it has just looked up, and uses the notes for one minute. This is faster, and helps if another service is briefly down. If the notepad is lost, the desk simply asks again.

**How we checked it:**

1. **Wrote the tests first**, and saw them fail.
2. **Sent the same order 8 times at the same moment.** Only one order was created.
3. **Switched off RabbitMQ and Redis, and kept ordering.** Every order was accepted, and every message arrived once they were back.
4. **Broke six rules on purpose**, one at a time. The tests noticed every one.

At this point the messages waited, because nobody was there to collect them. The coordinator, which collects them, came in Milestone 6.

## Step 6: Build the Payment Service (Milestone 5)

This is a **pretend** bank. It never touches real money, and it has nowhere to type a card number. It can:

- take a payment for an order
- give the money back (a refund)
- tell the coordinator how each payment went

To practise different situations, each order carries a pretend card with a name that decides what happens:

| Pretend card | What happens |
|---|---|
| `tok_success` | The payment works after about a second |
| `tok_declined` | The bank says no |
| `tok_delayed` | It works, but takes 15 seconds |
| `tok_duplicate_webhook` | It works, and the bank tells us twice |
| `tok_no_webhook` | It works, but the bank forgets to tell us |

**How does the bank tell us the result?** It calls us back when it knows. This is called a **webhook**. It is like a shop that phones you when your parcel is ready, so you don't have to keep asking.

**Rules it follows:**

| Rule | Why |
|---|---|
| One payment per order, even if asked many times | Nobody should pay twice |
| A refund happens only once, and only for a payment that worked | Nobody should be given money twice either |
| Each call is signed with a secret, like a wax seal on a letter | So nobody else can pretend to be the bank |
| If nobody answers the call, it tries again after 5 seconds, 30 seconds, 2 minutes and 10 minutes | The other side may just be restarting |

**How we checked it:**

1. **Wrote the tests first**, and saw them fail.
2. **Built a fake coordinator** that refused calls or didn't answer, and then accepted. The bank kept trying until it got through.
3. **Stopped the bank halfway through a payment.** When it started again, it finished the job.
4. **Ran two copies of the bank at once.** They shared the work without repeating each other.

The coordinator, which answers the bank's calls, came in the next step.

## Step 7: Build the coordinator (Milestone 6)

This is the part that connects everything. Until now, each system worked alone. Now an order goes from start to finish without anyone touching it:

1. The order desk says "a new order has arrived".
2. The coordinator asks the bank to take the payment.
3. The bank calls back: "it worked".
4. The coordinator marks the order as paid, takes the items off the shelf, and confirms the order.
5. It adds the order to the customer's totals.

This takes about two seconds.

The coordinator is two programs. One is the **receptionist**: it answers the bank's calls, checks the wax seal and writes the result down. The other is the **worker**: it does the steps.

**Rules it follows:**

| Rule | Why |
|---|---|
| Tick off every step in a notebook | After a restart, it knows where to continue |
| Throw a message away only when its work is done and written down | Otherwise a restart could lose an order |
| The same message twice changes nothing | Messages sometimes arrive twice |
| Refuse a payment result without the right seal | Someone could pretend that an order was paid |
| Put a message that can't be handled in a special box | Someone can look at it later, and nothing is lost |

**How we checked it:**

1. **Wrote the tests first**, and saw them fail.
2. **Ran all the real systems together** for the first time, and followed orders from start to finish.
3. **Sent every message twice.** The customer paid once, and the stock went down once.
4. **Stopped the worker in the middle of each step**, then started it again. Every order was finished.
5. **Placed 50 orders at once** for 50 items. All 50 were completed, and the shelf was empty.
6. **Restarted the post office (RabbitMQ) during an order.** This found a real mistake: the coordinator kept using a phone line that was already dead. Now it notices and dials again.

**What it didn't do yet:** cancel an order, give money back, or try again. That came in Milestone 7.

## Step 8: Clean up when something goes wrong (Milestone 7)

Now the coordinator can also clean up after a problem.

| What goes wrong | What it does |
|---|---|
| The bank says no | Cancels the order and writes down why |
| The customer paid, but the shelf is empty | Gives the money back once, then cancels the order |
| Another system doesn't answer | Tries again after 5 seconds, 30 seconds and 2 minutes |
| It still doesn't work after that | Puts the message in a list of failed messages and marks the order as failed, for a person to look at |
| The bank never calls back | After 2 minutes, calls the bank and asks |

While one order waits for its next try, the others carry on. The waiting happens in RabbitMQ, so a restart doesn't lose it.

**How we checked it:**

1. **Wrote the tests first.**
2. **Declined a payment, and ordered more than was in stock**, with all the real systems running. Both orders were cancelled, the money came back once, and the stock didn't change.
3. **Switched off the Inventory Service in the middle of an order**, then switched it on again. The order was finished without help.
4. **Used a test payment that never calls back.** The coordinator asked the bank and finished the order.
5. **Stopped the worker in the middle of a refund and of a cancellation.** It finished both after a restart.

**What it didn't do yet:** a person couldn't press "try again" on a failed message. Milestone 8 added that.

## Step 9: A control room for people (Milestone 8)

Until now, the only way to see a failed order was to look inside the database. Milestone 8 gives a person, the **operator**, a set of requests to see and repair everything. The web page in Milestone 9 will use them.

| What the operator can do | What it shows |
|---|---|
| Sign in | A password, then a pass that lasts an hour. Five wrong passwords lock the door for 15 minutes |
| See the summary | How many orders finished, how many failed, and how long they take |
| See every part's health | Which of the services, the database, RabbitMQ and the worker are working |
| Look up an order | Every step it took, with each try and how long it took |
| See failed messages | What failed, why, and how often it was tried |
| Press "try again" | Sends the message back and lets the order carry on, once |
| Place a demo order | Picks a customer, products and a test payment, and sends the order |

Some orders can't be fixed by trying again, for example when the bank has no record of the payment. These are marked **needs manual review**, so a person looks at them instead of pressing a button that can't help.

The pass is a signed note the browser keeps but the page's code can't read, so a harmful script can't steal it. The password is kept only in a scrambled form that can't be turned back.

**How we checked it:**

1. **Wrote the tests first.**
2. **Tried every request without signing in**, with a wrong or expired pass, and with a service's key instead. All were refused.
3. **Made an order fail, then repaired it through the requests.** It went on to finish, and a second "try again" was refused.
4. **Made a refund fail while an order was being undone**, then pressed "try again". The money came back once, and the order was cancelled.
5. **Switched off a service** and saw the health list say so.

**What it doesn't do yet:** there is no web page; that is Milestone 9. There is one operator account.

## Step 10: A web page for it all (Milestone 9)

Milestone 8 gave the operator requests, but only Postman could send them. Milestone 9 adds the **dashboard**, a web page at <http://localhost:5173>, built with React.

| Page | What it shows |
|---|---|
| Sign in | Username and password |
| Overview | How many orders finished, failed or wait for a person, and how long they take |
| Orders | Every order, newest first. Click one to see each step and each try |
| Failed messages | What failed and why, with a **Retry** button |
| Services | Which parts are working |
| Demo order | A form that places an order and follows it until it is done |

The page refreshes itself every few seconds, so you can watch an order move along.

**How we checked it:**

1. **Wrote the tests first**: 27 of them, for every page, including what it shows while loading, when a list is empty, and when something goes wrong.
2. **Used it in a real browser.** Placed an order from the form and watched it complete.
3. **Broke it on purpose.** Switched off the Inventory Service just after placing an order. The order failed after its retries and showed up under failed messages. Switched the service on, pressed **Retry**, and the order completed.
4. **Used only the keyboard** to move around the page.

**What it doesn't do yet:** there is still one operator account.

## Step 11: Final checks (Milestone 10)

The last milestone added no new features. It checked that everything works together, is fast enough and is safe, and made it easy to show.

1. **Tests of the whole system**, run the way an operator uses it, through the dashboard: place an order and see it complete within 5 seconds; break the Inventory Service, then fix it and press Retry; check that no program runs with administrator rights; check that errors never show internal details.
2. **Speed.** A script sent 300 orders, 10 every second. 95% were answered within 15 ms; the target was 300 ms. An order took about 2 seconds from start to finish; the target was 5. The results are in [PERFORMANCE.md](PERFORMANCE.md).
3. **Security.** Each of the 15 security rules was checked, with a test or a check on the running system as proof. They are listed in [SECURITY_REVIEW.md](SECURITY_REVIEW.md).
4. **Demo.** A script adds three made-up customers and five products. [DEMO.md](DEMO.md) is a 5-minute walk through the dashboard, with screenshots.
5. **A fresh copy.** The project was downloaded again from GitHub into an empty folder and started by following only the README.

## Step 12: Emails to customers (Milestone 11)

After the ten planned milestones, a **Notification Service** was added. It emails the customer when their order is confirmed or cancelled, and says whether their money was given back.

It is a simulation: the emails go to **Mailpit**, a test inbox that runs in Docker like everything else. Open <http://localhost:8025> to read them. Nothing reaches a real email address. Nothing needs to be installed besides Docker.

How it fits in:

1. Sending the email is the **last step** of every order, done by the Integration Engine like all the others. So it is retried, shows up on the dashboard, and can be retried by the operator.
2. The Notification Service writes the request down first, then sends the email in the background. If the mail server is down, the email waits and is tried again, while the order carries on.
3. It sends **one email per order and kind**, however often it is asked.
4. It never stores the customer's name or email address. It looks them up from the Customer Service when it writes the email.

**How we checked it:** 30 new tests. On the real system: an order that went through and one with a declined payment each produced one email. Then the test inbox was switched off, an order placed, and the inbox switched on again: the email arrived once, on the third try, and the order was never held up.

**Using a real email provider later** means filling in its SMTP details in `.env` (see ADR-024). No code changes.

## Step 13: Parcels on their way (Milestone 12)

Next came a **Shipping Service**. Like the Payment Service, it is a simulation: no courier and no address, just a parcel that moves on a timer.

1. Once an order is confirmed, the Integration Engine asks the Shipping Service for a shipment. It gets a tracking number such as `SB0123456789IN`.
2. A few seconds later the parcel is packed, then shipped, then delivered (3, 5 and 10 seconds; the times are settings).
3. When it is shipped and when it is delivered, the Shipping Service sends an event through RabbitMQ. It saves each event together with the change, so a RabbitMQ outage only delays it.
4. The Engine turns each event into an email: "Your order is on its way", with the tracking number, and "Your order has been delivered".
5. The order page on the dashboard shows where the parcel is. Like the rest of the dashboard, it needs the operator sign-in.

**How we checked it:** new tests for the Shipping Service, the Engine's shipping steps, the emails and the dashboard section; a system test that follows an order until it is delivered and finds all three emails. On the real system, an order placed on the dashboard was delivered about 20 seconds later and the customer had three emails.

## Problems we met, and how we solved them

| Problem | Solution |
|---|---|
| Windows security blocked one version of Python | Used a newer, digitally signed version, and left the security on |
| This computer already had its own MongoDB and PostgreSQL | Left them alone, and gave SyncBridge's copies different port numbers (like different door numbers) |
| A Docker download was cut off | Ran it again |
| Windows security blocked part of a database tool | Used the official version of the tool that doesn't contain that part, and left the security on |
| MongoDB very occasionally failed the first time it started, because two copies of it wanted the same door | Gave each copy its own door number |
| After RabbitMQ restarted, the coordinator used a connection that no longer worked | It now checks the connection first, and opens a new one |
| The new service needed new keys, but the password file already existed | The script now adds only what is missing and never changes what is there |
| In a browser set to dark mode, the dashboard's form fields had light grey text on white | Told the browser the page is always light |
| Breaking a service to test a failure takes about three minutes, because of the waits between tries | Kept the real waits for the demo; the tests use shorter ones |
| The database server only creates databases the very first time it starts, so an existing installation would never get the new one | A small setup step now adds missing databases at every start |
| After the Engine was rebuilt, the dashboard said "The Engine answered 502" | The dashboard's web server kept the Engine's old address. It now looks the address up again every 10 seconds |
| A repeated "shipped" message was handled twice at the same moment in a test | Harmless: both ask the Notification Service for the same email, and it sends one. The test now checks the outcome rather than the count |

## What comes next

All ten planned milestones, the Notification Service and the Shipping Service are built. Ideas for later are listed in [ROADMAP.md](../ROADMAP.md).

## Try it yourself

You need Docker, [uv](https://docs.astral.sh/uv/) and Python 3.14. Run these from the project folder, one at a time:

```powershell
uv sync
```

```powershell
uv run python scripts/create_env.py
```

```powershell
docker compose up -d --build --wait
```

Then open <http://localhost:8002/docs> to see everything the Customer Service can do, <http://localhost:8004/docs> for the Inventory Service, <http://localhost:8001/docs> for the Order Service, and <http://localhost:8003/docs> for the Payment Service. To watch a whole order, run the Postman folder "Integration Engine: whole order". To watch orders being cancelled, run "Integration Engine: orders that fail" after it. To try the operator's requests, run "Integration Engine: operators". Or open the dashboard at <http://localhost:5173> and sign in as `operator` with the password `OPERATOR_PASSWORD` from your `.env` file. To stop it all and keep your data:

```powershell
docker compose stop
```

## Small dictionary

| Word | Meaning |
|---|---|
| **API** | A list of requests that a program understands |
| **Service** | A program that does one job for other programs |
| **Database** | Where information is kept safely |
| **Container** | A sealed box that holds a program and everything it needs |
| **SKU** | A short code that identifies a product, such as `KB-001` |
| **Port** | A numbered door that a program listens at |
| **Test** | A program that checks another program |
| **Git and GitHub** | The history of the project, and the website that stores a copy |
| **API key** | A password that one program uses to prove who it is to another |
| **Message (event)** | A note that one program leaves for another, such as "a new order has arrived" |
| **Dead-letter queue** | A box for messages that could not be handled, so they are not lost |
| **Webhook** | A call that one program makes to another when something has happened |
| **Log** | A diary that a program writes about what it did |
| **Milestone** | A piece of work that is finished and checked before the next begins |
