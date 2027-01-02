# Security: a page of its own, with CrowdSec behind it

Status: approved on 2027-01-02. Step 1 is being built. The owner's words on 2027-01-02: start with CrowdSec, "in a security page, totally separate and
very well integrated with the system".

## What and why

CrowdSec reads logs, recognises attacks (guessing passwords, looking for holes, robots that try thousands of addresses), and
says which address is behind them. The panel shows that on a page of its own, ties each attack to the app it was aimed at, and
later blocks the address.

**Goals**

- One place that answers: is somebody attacking us, whom, and what was done about it.
- A team sees attacks on its own apps. Platform admins see the whole server.
- It is a plugin: on and off at runtime, its engine updated by itself. Apps work the same without it.

**Not goals:** our own attack rules, antivirus, a firewall for the content of requests (a later step), replacing the
fail2ban that runs on a server already.

**It would be a failure if** it locked out the owner or a good visitor, if one team saw another's visitors, or if an app went
down because CrowdSec did.

## The page

`Security` in the left menu.

```
Security                                                    Watching only
[ Overview ]  [ Attacks ]  [ Blocked ]  [ Always allowed ]

Attacks today   Addresses   Apps attacked   Blocked
     41             17            3             0

[ attacks by hour, 7 days ]

Aimed at                         What they tried
shop          29                 Looking for holes     31
blog          12                 Guessing passwords    10

To put right in your projects
shop   The database can be reached from outside            [ Open ]
```

- **Overview**: the numbers, the graph, the apps attacked most, and what the Security tab of each project says to put right.
- **Attacks**: a list with search, period, app and kind. A click opens a window: the address, its country, what it did and when,
  which apps, and the buttons `Block` and `Always allow`.
- **Blocked**: who, why, by whom, until when, and `Let in`.
- **Always allowed**: addresses that are never blocked. Your own is offered with one click.
- **Platform admin, Security**: is the engine running, which logs it reads, watching or blocking, and for how long it blocks.

Owners and admins of a team see its attacks; members only the numbers. Blocking is for platform admins, because an address
is blocked for the whole server.

## Tied to the rest of the panel

| Where | What |
|---|---|
| A project's Security tab | attacks on this project in the last 7 days |
| Projects and Overview | a sign on an app that is under attack now |
| Activity and audit log | every block and every "always allow", with who did it |
| Notifications | many attacks in a short time, and when the engine stops |
| Command line | `tetra security`, `attacks`, `block`, `allow` |
| AI apps | may read, change nothing |

## How it works

```
visitor -> web server -> router -> app
                           | log
                         panel -> CrowdSec -> attacks -> panel (by app and team)
```

1. **The engine** is the official image `crowdsecurity/crowdsec`, locked to an exact version (1.8.3 today, MIT licence), in a
   container of its own. It gets neither the Docker socket nor a public port.
2. **The panel passes the router's log on to it**, over CrowdSec's own way for that (the HTTP source). The panel reads this log
   already for Analytics, and knows the visitor's true address, which the router behind a web server doesn't.
   *An address from `Cf-Connecting-Ip` counts only when the request came through Cloudflare.* Otherwise an attacker could write
   somebody else's address there and get them blocked.
3. **The panel asks the engine for attacks** once a minute, finds the app by the domain, and keeps them in a table of its own
   for 90 days, like addresses of sign-ins.
4. **What comes after `?`** isn't in the log, because it can hold keys. So attacks that are only visible there aren't seen. The
   firewall for requests in step 4 closes that.
5. **Nothing leaves the server** at first: the connection to CrowdSec's own service is off.

Two plugins: `security`, which exists, gets the page; the new `crowdsec` adds the attacks to it and is off at first.

## Ways that were weighed

| Way | For | Against |
|---|---|---|
| **The engine in a container, its page in the panel (chosen)** | separate, updated alone, no Docker socket | the panel has to pass the log on |
| The engine reads Docker itself | less of our code | needs the Docker socket, which is the whole server, and sees the web server's address in place of the visitor's |
| Only CrowdSec's own website | nothing to build | addresses of visitors go out, no teams, not in the panel |

## Order

Each step has a pull request and a yes of its own.

1. **The page and watching.** The engine reads the log of the apps. Nobody is blocked. `Block` isn't shown yet.
2. **The rest of the server**: sign-ins over SSH, mail, and the sites beside the panel. Their logs are only read.
3. **Blocking**, after at least two weeks of watching and a look at who would have been blocked. By hand first, then by itself.
   Visitors through Cloudflare have to be stopped at the router and the others at the server's firewall; that needs a short
   design. The owner's addresses, Cloudflare and the server itself can never be blocked. When the engine is down, everybody
   gets in.
4. **More**: the firewall for requests, and the list of known attackers.

## For the owner to know

- **The list of known attackers** has a condition: who doesn't share gets 3,000 addresses, who shares gets 15,000. Sharing sends
  out the attacker's address and the kind of attack. CrowdSec's price page ties commercial use of its data to a partner
  programme. So the list waits until they say that it may be used for hosting.
- **Room on the server**: the engine's image and data need some. How much memory it takes isn't in its documentation; the
  trial measures it, with a ceiling of 512 MB.
- Putting the engine on the live server needs a yes of its own.

## Done when

- A test with two teams shows that neither sees the other's attacks or visitors.
- On a real Docker in CI, a run of requests for known holes becomes one attack, on the right app, with the visitor's address.
- A forged `Cf-Connecting-Ip` doesn't put the blame on somebody else.
- With the engine stopped, apps answer as before, and the page says that nobody is watching.
