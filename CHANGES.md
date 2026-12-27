# What's new

## 0.27.3
**What should I do now?** Tap **What now?** on Today (or ask Life OS "what should I do now?"). It looks at how long
you have before your next calendar event or work, where you are (at the computer, out and about, at home) and the
time of day (calls in office hours, errands while shops are open, the garden in daylight), and picks the to-dos that
fit, most urgent first, saying why. Change the time or place to ask again.

## 0.27.2
**The evening message lists everything in tomorrow's diary**, in time order, with whose it is (it used to
show only each person's first thing). Something in both your calendars is listed once.

## 0.27.1
**"Sort it for me" on your own Google Tasks too.** Things in your My Tasks list (the ones marked Google Tasks)
now have the same button as every other to-do: Life OS works out the next step, links and what to buy. It never
changes your own task's notes.

## 0.27.0
**Faster, steadier and safer: a check-up of the whole of Life OS.**
- **Opens at once.** The phone shows your last Today and To-do straight away (marked "Updating…") while it fetches
  new ones. Your to-do lists are read from Google in one go instead of one by one.
- **No more long hangs.** Each try at a slow Google answer gives up after 20 seconds instead of 60 (with one more
  try, about 40 seconds at most), and when Google can't be reached it isn't asked again for every list. A slow photo
  upload no longer holds up everyone else.
- **Updates arrive whole.** Each phone gets the new version complete, never a mix of old and new screens. If you're
  in the middle of something, a Reload button appears instead of the app jumping.
- **Nothing you add offline is lost.** Fixed a case where items kept on the phone while offline could be dropped
  when they were sent.
- **Notifications.** Every phone gets them even if another phone's link has expired. Ones held for quiet hours are
  kept until they've really gone, and evening reminders only count as sent once they have.
- **Repeating to-dos.** A hiccup while adding the next one can't lose it: it's added again on the next check.
- **Safer.** Tighter limits on what the assistant can switch (never whole rooms or the whole house at once, and
  scenes you haven't allowed need a tap), a pause after repeated wrong household keys, and the app's pages only run
  Life OS's own code.
- **Private things stay private.** Anything that looks like a password, a PIN, a gate or alarm code or the Wi-Fi
  (in the home manual or home details) is kept from the assistant, Google Tasks, the spreadsheet copy and the kitchen
  display, even if Private wasn't ticked. Ones saved before are taken off Google Tasks.
- **Google back after a blip.** If Google couldn't be reached when Life OS started, it tries again every 5 minutes
  instead of saying no account is connected until a restart.
- **Kitchen display** says when it last updated if Life OS can't be reached.

## 0.26.6
- **Today has a new "Next 7 days" list**: dated to-dos and your own Google Tasks due in the coming week, under what's due now.
- **Fixed: an old list when you switch back to Life OS.** Today, To-do and Lists now reload every time you come back to
  the app, straight from Google, so something you've just added with Gemini shows up.

## 0.26.5
- Your own Google Tasks list (My Tasks) now shows in Life OS: in To-do and in Today's "due" list, with a
  "Google Tasks" label. Reminders with a date stay in Google Tasks so their times still work; tick them in either place.
- Each adult sees only their own My Tasks. If that list can't be read, the rest of the to-dos still show.

## 0.26.4
**Fixed: "Nothing to do" when Google had signed you out.** If Life OS can't read your to-dos, the To-do tab now says
why, with a Reconnect Google button. New public page, About Life OS and privacy (/app/about.html), which Google needs
before Life OS's Google sign-in can last longer than 7 days.

## 0.26.3
**The briefs always say something.** On a quiet evening the assistant sometimes answered only "No action needed", so
Today kept an older brief. Now each brief always gives what's on, even if it's a quiet day. Check everything says
plainly when a brief didn't run because Gemini's free allowance ran out.

## 0.26.2
**Fixed: the morning brief and evening reset not showing on Today.** Since the assistant moved to Gemini's free
Flash-Lite model for scheduled jobs, it often sends the brief as a notification and then says nothing more, so Today
kept an old brief. Now Today shows what it sent. **New in Check everything: Briefs**, which says when each brief last
ran and whether it reached Today, or why it didn't.

## 0.26.1
**Fixed: stars (\*\*) in the morning brief.** The assistant sometimes wrote in a format meant for bold and lists, and
Life OS showed the marks instead. Briefs, Ask answers and notifications are now plain words (lists get a •), including
the briefs already saved, and the assistant is told to write plain text.

## 0.26.0
**A new look, built like an Android app.** Life OS was a few very long pages (Home was 33 phone screens long). Now:
- **Four tabs at the bottom:** Today, To-do, Lists and Home. Lists (shopping and the week's dinners) has its own tab.
- **"Search or ask Life OS" at the top** of every tab: find anything, or ask a question straight from there. Your
  initial, top right, opens Settings.
- **Home is five tiles** (House, Family, Money, Plans, Where things are). Each opens a short list, and each item opens
  its own page. Settings is a short list too.
- **One line per to-do.** Tap one to see the rest: the suggestion, Find time, snooze and Change. A label says when one
  needs you ("Quick question", "Options to buy").
- **The arrow at the top goes back up a level**, and Android's Back button works everywhere.
- Today puts what needs you first. Clearer text (Android's own size; Large and Extra large still in Display and
  reading), softer colours, and dark mode follows your phone.

## 0.25.0
**The Life OS phone app (Android), free: no MacroDroid needed.** When your phone joins the car's Bluetooth, your car
programme starts by itself, and the breaks between songs are said on the phone, even with the screen off. Leaving the
car stops it. Get it from Settings, Radio: Download the Life OS phone app, then Link the Life OS phone app (it signs in
with a one-time code) and choose your car. Your own Life OS signs the app with a key only your household has, so newer
versions install over the old one. The app can only start and stop the radio and say its breaks.

## 0.24.4
More free Gemini allowance, and safer about it: when a model is busy or used up, Life OS now tries Gemini 3.6 Flash,
3.5 Flash-Lite and 3.1 Flash-Lite (each has its own free allowance) instead of 3.7 Flash, which isn't in the free tier.
A model that says its day is used up is looked at again after an hour, in case Google meant the minute.

## 0.24.3
**Fixed: the radio not starting in the car.** Spotify only lists a phone once its app wakes up, which is often a little
after the phone joins the car's Bluetooth, so the programme gave up at once. Now it keeps trying for 3 minutes.
**The hello comes first.** A programme started by the car says its opening break (the time, your day) as soon as the
Radio is open on your phone, instead of after the first few songs.

## 0.24.2
Check everything no longer shows a red "Add this exact redirect URI" when the address is already in Google Cloud. Life
OS only has the copy of the Google client file made when it was downloaded, so it can't see addresses added later:
it's now a reminder to check, not a failure.

## 0.24.1
Fixes "The download didn't match the update feed" when installing 0.24.0 from Settings: the release now builds the
update file once, so the feed's check always matches. Same features as 0.24.0 (Search, and moving to a server).

## 0.24.0
**Ready to move Life OS to an always-on server.** Settings, Updates and this computer, **Move Life OS to a server**
copies everything (to-dos, settings, Google and Spotify sign-ins, files) to a server that's waiting for it, in one
tap, with no keys to type. The phones keep the same address and stay signed in. Before anything moves, a full copy is
kept on this computer (in a "before-move" folder), and this computer stops doing anything itself, so nothing happens
twice. To go back, open Life OS on this computer and press **Use this computer again**.
The move only works through your own Cloudflare address, with a one-off code that runs out after an hour or three
uses. The backup passphrase never travels: set the server's own backups in Settings, Backups.
Setting up the server: `scripts/install-server.sh` (see `docs/server.md`).
**Search.** A Search button at the top of every screen (or Ctrl+K on a computer) finds screens, settings and your own
things: to-dos, shopping and other lists, renewals, dinners, bills, the home manual, where documents are kept, what's
in each box, the freezer, the contents list, people and presents, trades and home details. Tap a result and Life OS
opens that screen at that part, with that section open. Searches stay in Life OS: nothing goes to the assistant.

## 0.23.8
**Fixed: the radio stopping after a break in the car.** When the car (or headphones) had already restarted the music
over Bluetooth, Spotify refused Life OS's "carry on" and the programme ended. Now Life OS sees the music is playing and
carries on counting songs. Later breaks say "Later today" for the diary, so "Coming up" only means the next song.

## 0.23.7
**Radio: a better voice on the phone.** Breaks on a phone are now read by the phone's own voice (on a Pixel, Google's
natural British voice) instead of this computer's. Settings, Radio, "Voice for breaks on a phone" switches back.
**Radio: starts in the car.** A programme can start when your phone connects to the car's Bluetooth and stop when it
leaves, instead of at a set time. Settings, Radio, **Make the car links**, then a free automation app on the phone
(MacroDroid) calls one link when the phone connects to the car and the other when it disconnects. With several such
programmes, the one whose time today is nearest plays (so Commute in the morning, Commute home after work).
**Radio: nothing twice in one journey.** Each diary item and each news story is said once per programme, and two
headlines about the same story (from different feeds) count as one.

## 0.23.6
**Radio mornings.** When a programme starts by itself on your phone, the notification opens the Radio straight away
(tap Play the breaks on this phone). If Spotify can't see your phone at the start time, you get one message and Life OS
keeps trying every minute for 15 minutes, so opening Spotify a little late still works. In a programme, **Use the
phone or speaker playing Spotify now** makes it keep to that exact device.

## 0.23.5
**Radio: the right phone when two have the same name.** A programme can remember one exact Spotify device, so with a
shared Spotify account it starts on your phone, not one with the same name. If that phone isn't open in Spotify,
the programme doesn't start on another phone; you get a message instead.

## 0.23.4
**Radio: commutes that change by the day.** A programme that starts before work can have its own commute minutes for
each day (blank days use the usual), and can last exactly as long as the commute. New: **Commute home**, which starts
when your work finishes that day (from your work hours) and lasts the journey.

## 0.23.3
**Radio: a different playlist each time.** When you change a programme you can tick several of your playlists under
"Or pick one of these at random each time". Every time the programme starts it plays one of them, chosen at random
(songs still shuffled if Shuffle is on).
Fixed: on a Sunday, the life admin hour now sees an hour already booked for the coming week.

## 0.23.2
**Saved settings now take effect straight away.** Changing the address for phones, a key or the Gemini model in
Settings > Keys and addresses and pressing Save and restart used to keep the old value until Life OS was quit and
opened again. Now the restart picks up what you saved.

## 0.23.1
**Sign in a phone from Settings.** Settings > Updates and this computer > Sign in a phone shows a code for each grown-up
to scan with the phone's camera: it signs that phone in once, within 10 minutes, with no household key and no need for
the menu bar icon. There's a link to open on the phone too. Only someone already signed in as a grown-up can make one.

## 0.23.0
**One free address for both phones, no Tailscale.** Life OS can now be reached through a free Cloudflare address
(lifeos.<your-name>.workers.dev). Cloudflare passes each request to Life OS on the home computer through a
Cloudflare Tunnel, so Life OS is never opened up on your home network, and nothing is kept at Cloudflare: Life OS's own
sign-in (the household key, then a cookie on each phone) still decides who gets in. Pages that only open on the computer
itself (the household key page, the set-up page, Quit) never open through the Cloudflare address. The Tailscale
address keeps working too. Set-up: see cloudflare/README.md, then put the new address in Settings > Updates and this
computer > Keys and addresses > Address for phones.
**When the computer is off or asleep,** the Cloudflare address answers for it: the app still opens on the phones,
shows the last saved Today, to-dos, lists and dinners, and keeps what you add or tick until the computer is back (it
checks every 30 seconds). The phone app never saves an error page over its own copy any more.

## 0.22.0
**Life OS Radio.** Your own radio station: Spotify plays your music, and every few songs Life OS pauses it between two
songs for a short break, then starts the next song from the beginning. A break can have the time, what's on today,
to-dos due, the weather, bins tonight, school kit, dinner, parcels, birthdays and headlines, with the topics you
chose (Milton Keynes, NHS, whatever you like) first, from BBC news feeds or any RSS feed you add. Tap **Radio** on
Today to play a programme; **News now** has a break straight away, **Music only** stops the breaks, **Stop** pauses.
**Programmes for the time of day.** Each programme has its own days and start time, or "45 minutes before my work
hours" for the commute (using the work hours in Settings; not on bank holidays or a day of annual leave), how long it
runs, whose Spotify, where it plays (your phone, the Google speaker or another Spotify device), a playlist, how many
songs between breaks and what goes in them. Three come ready to change: Commute (phone, starts by itself before
work), Breakfast (kitchen speaker, weekdays at 7) and Weekend morning. A programme marked "start by itself" starts on
its own at its time; on the speaker never in quiet hours, while you're away, or when Home Assistant says nobody's in.
On a phone, keep Radio open (it keeps the screen on) and the breaks play there; if it isn't open, the music just
carries on. On the speaker, Life OS says the break there and hands it back to Spotify.
**Setting up:** Settings, Radio: make a free Spotify app at developer.spotify.com (steps on the page), paste its
Client ID, and each grown-up presses Connect my Spotify. Spotify only lets apps play and pause for Premium accounts.
Optional: let the assistant word the breaks like a presenter (it's only given the same facts, and the headlines are
never treated as instructions).

## 0.21.2
**Adding a to-do is instant.** Before, the Add box waited for the assistant to sort the job before saving it, and when
Gemini was busy (it often answers "high demand" and Life OS then tries again and tries other models) that could take
20 seconds or more, and sometimes the phone gave up and kept it as offline. Now the box clears straight away so you
can add the next one, Life OS files the job at once by its own rules, and the assistant sorts it properly in the
background: a few seconds later it moves to the right list with a date, priority and next step, and the list on
screen updates by itself. If you've changed or ticked it in the meantime, your change wins. If Life OS doesn't answer
within 8 seconds the job is kept on the phone and sent when it can, and it's only ever added once.
**Gemini answers sorting jobs faster.** For small sorting jobs (to-dos, suggestions, brain dumps, letters, the fridge
photo) Life OS now stops as soon as the assistant has given its answer, instead of asking it to reply once more,
which saved a whole extra request each time. Gemini is also told to answer with the tool straight away and think briefly
(GEMINI_QUICK_THINKING in .env changes how long; "default" leaves it to the model). A model that doesn't take that
setting is simply asked again without it.

## 0.21.1
**Google Keep shopping lists.** Gemini keeps shopping lists in Google Keep, and Google doesn't let apps read Keep on
personal accounts. Share the Keep list to Life OS (Keep: ⋮ > Send > Life OS) and its items come in as Shopping; ticked
ones are left out.
Releases: GitHub's Apple-chip Mac machines kept being unavailable, so every build was marked as failed (and you got
a "Run failed" email); that build is dropped (the Intel Mac app runs on Apple-chip Macs too). Pressing Run workflow
twice for the same version now just says it's already published instead of failing.

## 0.21.0
**Works for a while with no signal.** If your phone can't reach Life OS (the computer's asleep, or Tailscale is off),
the app still opens and shows the last Today, to-dos, lists and dinners it was sent, with a note saying when. Ticks
and new to-dos are kept on the phone and go through by themselves once Life OS is back (it checks every 30 seconds).
The copy stays on that phone only, and signing out clears it.
**A spreadsheet copy in Google Drive** (Settings > Backups > Make the spreadsheet): a Google Sheet with a tab for
each kind of thing Life OS keeps (renewals, bills, chores done, dinners, contacts, projects, tradespeople, things
bought, trips, gift memory, work hours and more), brought up to date every hour when something changes, so it's
readable even when the computer is off. Life OS can only reach the files it makes in your Drive, nothing else. The
documents list, home contents, boxes, freezer, Wi-Fi password and babysitter sheet are never put in it. It needs
each of you to press Connect again in Settings > Google accounts (and tick Google Drive) and the Google Sheets API
switched on in Google Cloud.
**Your Google Tasks in Life OS.** To-dos already in your Google Tasks (My Tasks) before Life OS was connected were
left alone; Settings > Gemini and Google apps > **Bring in what's already in my Google Tasks** sorts them into Life
OS's lists in one go (ones with a date stay where they are). Your other Google Tasks lists now show in To-do > Lists
under My own lists for everyone, including whoever holds the shared lists.
**When Gemini is busy.** Google often answers "this model is currently experiencing high demand" (a 503) for one
model while others are fine, so Life OS now tries the next Gemini model (gemini-3.7-flash, then
gemini-3.5-flash-lite; GEMINI_FALLBACK_MODELS in .env changes them) and keeps using whichever answered for the rest
of that request. If they're all busy, the message says which were tried and stays in the Ask conversation with a
Try again button, instead of a notice that fades away. More Gemini models to choose from in Settings.
**Share from the Gemini app.** Ask Gemini on your phone for a week of dinners (or anything list-like), tap Share and
pick Life OS: it opens sorted, with the dinners going into the meal plan on their days, the shopping list onto
Shopping and any jobs as to-dos, for you to check before anything is added. Gemini's chat ("Here's a plan...",
"Enjoy!") and cooking steps are left out, and it works even when Life OS's own assistant is busy. Dinners with no day
take the next evenings with nothing planned. Pasting into "Get it out of your head" does the same.

## 0.20.0
Getting things in faster. **Brain dump** (Today, or "Lots to add?" in Add): type or paste a long ramble and Life OS
splits it into to-dos, shopping and calendar dates for you to check before anything's saved. **Snap a letter**: a
photo of a school letter, appointment card or bill gives its dates, jobs and amount to pay to confirm (the photo goes
to the assistant once and isn't kept; paying is only ever a to-do). **Email to to-do**: give an email the label
"Life OS" in Gmail and it becomes a to-do with a link back. One evening **Tomorrow** message at 7pm (bins, school
kit, first appointments, what to wear for the weather, dinner, parcels, birthdays) instead of separate ones, and
"what's on tomorrow" on the speaker. **Freezer list**, counted by "What can we make?", with a nudge for anything in
three months. **Loft and garage boxes** with printed QR labels that open the box's list, and "Where are the
Christmas lights?". **Guests**: a Wi-Fi code to scan, a guest sheet to print, visits with a room-ready checklist,
and the Wi-Fi on the kitchen display while they're staying. **Something's broken**: finds the warranty or receipt,
explains your Consumer Rights Act position by date, and writes the claim to the shop as a Gmail draft (or files a
repair job). **Kids' routines** on the tablet: morning and bedtime picture checklists, a "leave in 10 minutes"
countdown, and a star for each one finished. **Check the Google set-up** in Settings checks each step and links
straight to the fix.
**Google speakers without Home Assistant**: Settings → Voice and speakers → Find speakers, choose one, Save, Say
something. Life OS speaks the morning brief, the Tomorrow message and reminders straight to the Nest speaker over
your Wi-Fi (the Mac's own British voice, or Google Translate's). To ask or add things, talk to the speaker as usual:
"remind me to ..." lands in Google Tasks and comes into Life OS.
**Work hours** for each grown-up (Settings → Work hours): up to three blocks a day, night shifts that run into the
next morning, and bank holidays off (gov.uk's list for England and Wales, Scotland or Northern Ireland). They count as
busy wherever Life OS looks for a free time: tradespeople's visits, blocking time for a job, the admin hour, date
night, the school run, childcare gaps, "is anyone in for the parcel" and the assistant's "find a free time". An all-day
"Annual leave" or "Day off" in your calendar frees that day (it no longer counts as being away; "Holiday" and "Away"
still do).
Fixes: the sign-in page now says when it can't reach Life OS (instead of an empty "Who is using this phone?"), with a Try again button; when Gemini has a passing problem on its side (such as "the model is overloaded") Life OS tries again twice before giving up, and the message now includes Google's own reason; Gemini is given simpler descriptions of Life OS's tools (no empty inputs, open-ended inputs as JSON text), which it has answered with "internal errors" before; dates with day numbers no longer break on Windows; QR code labels are escaped. Speakers: Settings → Voice and
speakers has a "Life OS address for Home Assistant" (this computer's name on the home network, e.g.
http://joes-macbook.local:8800), used in the Home Assistant files and the integration download, instead of an
address Home Assistant couldn't reach (localhost or the Tailscale one).

## 0.19.0
Christmas: a budget for each person with ideas from Gift ideas, what's bought, what it cost and whether it's
wrapped; the cards list; and the key dates (Royal Mail's last posting days, your own, and nativity, carol
concerts and the like from the calendar), with a countdown on Today and the kitchen display. Phones sign in by
scanning a code: Life OS icon at the top of the Mac's screen → Show household key. Settings → Updates and this
computer → Set up phone access runs Tailscale for you and saves the address. Meter readings with a monthly
reminder, read from Home Assistant where there's a meter sensor, and an email to the supplier in Gmail drafts.
School kit: PE, packed lunch and other kit days, said at 6:30pm the night before (holidays skipped), and "lost
something?". Garden: frost and watering warnings from the forecast, and the month's jobs. What can we make?: take a
photo of the fridge (or type what's in it) for three dinners and what to buy. A weekly A4 sheet for the fridge
door. A home contents list for the insurer, with photos and receipts. Documents: where each one is kept and when it
expires ("Where's Leo's passport?" works on the speakers too).
Fixes: add Google's sign-in file from Settings → Google accounts (choose the downloaded file, or paste the client
ID and secret) instead of copying it into a hidden folder; adding a to-do no longer sits on "Sorting it…" when the
assistant is slow or out of credit (after 20 seconds it's filed by Life OS's own rules); a Google service that's
switched off in your Google Cloud project is now explained, with the link to switch it on; the babysitter sheet printed as a blank page; a phone
coming in through Tailscale is no longer treated as "this computer"; form mistakes now say so in words.

## 0.18.0
Talk to Life OS on a Home Assistant Voice speaker: it's now a Home Assistant conversation agent (download the small
integration from Settings > Voice and speakers) and keeps listening when it asks you a question back. Parcels from
dispatch and "out for delivery" emails on Today and the kitchen display, with a nudge when one's due and nobody's
in. Bin days from the council (Home Assistant's Waste Collection Schedule) or your own rota, with a reminder and
an announcement the night before. A printable babysitter sheet. Date night: evenings you're both free, a message
for the babysitter, ideas nearby. On the kids' tablet: a reading log, homework to tick and a weekly star chart.
A fair cleaning rota for the two of you, with the robot vacuum run while the house is empty. Car running costs:
fuel, cost per mile, servicing by mileage, and MOT advisories (typed, or from DVSA's MOT history API). A live test
of every Gmail, Tasks and Calendar feature against your real accounts that sends nothing.
Fixes: the assistant's errors in plain English ("Your Claude account has no credit left..."); "Show household key"
on the menu bar icon; signing in at http://localhost on the Mac now sticks in Safari; choose the Gemini model in
Settings (gemini-3.8-flash is the new default).

## 0.17.2
Phone notifications now switch on even when the notification key brought across from an older install can't be
read: Life OS keeps the old file beside it and makes a new key, so each phone turns notifications on once more. If
notifications still can't start, the message on the phone and Settings > Check everything now say why.
The Intel Mac app is rebuilt so notifications and encrypted backups work on it: download it again from the
release page and replace the copy in Applications (an update file can't fix this one).

## 0.17.1
Life OS now finds its own updates on GitHub (japple-dotcom/lifeos): Settings > Updates offers each new version, and
the overnight install works without downloading files.

## 0.17.0
Settings > Check everything tests every connection from the app and says what to fix. Nightly encrypted backups to
a USB stick or a synced folder (Google Drive, iCloud Drive, OneDrive), each one opened again and checked, with
restore from Settings. Kids' chores on the kitchen tablet (they tick, grown-ups pay). Ask for a better price when a
bill or renewal goes up: a call script, an email in your Gmail drafts and where to compare. Away mode for trips
(heating down, lights at dusk, an evening house check, heating back up for your return). Add a dinner from a recipe
link. Seasonal house jobs each month. A Sunday agenda for the two of you. A birthday party planner with invites as
Gmail drafts and replies read for you. Voice: an option to send everything a dedicated speaker hears to Life OS.

## 0.16.0
Life OS talks: answers and announcements on your Google speakers through Home Assistant (Google closed voice apps
on its speakers in 2023, so fixed phrases go through Google Home routines), anything at all through Home
Assistant Assist ("ask Life OS to..."), and an Ask button on the kitchen display. Things Gemini adds to your
to-dos that are shopping go straight to Shopping. New: a "Getting set up" checklist, bills and direct debits with
a warning when one goes up, trips with packing lists and an Away entry, photos and PDFs kept with renewals, the
home manual, bills and trips, the school run, weekly pocket money and saving goals, the weekly energy and heating
report, and a weekly life admin hour. Fixed: a rare mix-up when several screens loaded at once, and number boxes
that weren't styled.

## 0.15.0
Life OS is now an app: it opens a setup page the first time, keeps your data apart from the app, and updates
itself from Settings (or an update file) with automatic roll-back. New: subscriptions and monthly spending,
MOT and tax from your car's registration, school holidays and childcare gaps, appliance care from real use,
the cheapest time to run appliances (Octopus), dinners that learn what you like, gift memory, a home manual
Gemini can read, and visits that say who'll be in.

## 0.14.0
Predictions of what you'll need, ordering the shopping online, receipts and school emails, quotes from several
firms, the Sunday look ahead, the leaving home check, sharing into Life OS, and working offline.
