# Alexa Google Maps

An unofficial Alexa skill that tells you travel times, with live traffic, from Google Maps.
It's a modern rewrite of [ndg63276/alexa-googlemaps](https://github.com/ndg63276/alexa-googlemaps)
on Google's current **Routes API**. The Directions API that the original used is now legacy, and new
Google Cloud projects can't enable it.

## What you can say

| Say | What happens |
|---|---|
| "Alexa, ask google maps how long to get to Coventry" | Travel time from your Echo's address |
| "Alexa, ask google maps for directions from London to Glasgow" | Travel time between two places |
| "Alexa, ask google maps how is my commute" | Home to work |
| "Alexa, ask google maps how is the traffic home" | Work to home |
| "Alexa, open google maps" | Asks what you'd like to know |

Example answer: *"Right now, it takes 45 minutes to get to Coventry, via M6. It's 25 miles. Traffic is adding about 7 minutes."*

## Cost: free

You have two free options for the Google key.

**Option A: Google Maps Demo Key (easiest; no credit card).**
Get one from [Google Maps Platform](https://mapsplatform.google.com/maps-demo-key/). It works with this skill,
including live traffic: tested against the Routes API in December 2026. It has a daily request limit set by Google,
and the skill makes one request per question. When the limit is reached, Google stops answering until the next day,
with no charge, and Alexa says "the Google Maps daily limit for this skill has been reached". Put the demo key in
`GOOGLE_MAPS_API_KEY` and skip step 1 below.

**Option B: your own Google Cloud key (higher limits).**
Live-traffic routing is billed on the Routes API **Pro** tier, which includes **5,000 free requests a month** (see
[Routes API usage and billing](https://developers.google.com/maps/documentation/routes/usage-and-billing)).
Google requires a billing account on the project, but step 1 below sets a **daily quota cap**, so you can never go
over the free allowance, even if your key leaks.

AWS Lambda's free tier covers the hosting.

## Setup: Alexa-hosted (easiest: no AWS account needed)

Amazon hosts the code for free inside the Alexa developer console. You need only an Amazon account (the one your
Echo uses) and a Google key: the [Maps Demo Key](https://mapsplatform.google.com/maps-demo-key/) or your own
(see "Get a Google Maps API key" below).

1. **Create the skill.** Sign in to the [Alexa developer console](https://developer.amazon.com/alexa/console/ask)
   with your Echo's Amazon account and choose **Create Skill**.
   * Name: `Google Maps`. Primary locale: the language your Echo uses, for example *English (UK)*.
   * Type of experience: *Other*. Model: **Custom**. Hosting: **Alexa-hosted (Python)**, in the region nearest you.
   * Template: **Start from scratch**. Click *Create skill* and wait a minute while it's set up.
2. **Interaction model.** *Build → Interaction Model → JSON Editor*. Replace everything with the contents of
   [`skill-package/interactionModels/custom/en-US.json`](skill-package/interactionModels/custom/en-US.json).
   All the English files are identical. Click **Save**, then **Build skill**.
   If the console rejects the invocation name `google maps`, change `invocationName` to something like `my maps`.
3. **Code.** Open the **Code** tab.
   * Open `lambda/lambda_function.py`, replace everything with [`lambda/lambda_function.py`](lambda/lambda_function.py) from this repo.
   * Create a file `lambda/google_routes.py` (the *New File* icon) and paste [`lambda/google_routes.py`](lambda/google_routes.py).
   * Create a file `lambda/settings.json`, paste [`lambda/settings.example.json`](lambda/settings.example.json), and fill it in:
     your key in `GOOGLE_MAPS_API_KEY`, plus `WORK_ADDRESS` and, optionally, `HOME_ADDRESS`. The other settings are
     described in the table under "Create the Lambda function" below.
   * Click **Save**, then **Deploy**.
   Leave the template's other files (`utils.py`, `requirements.txt`) alone; they're harmless.
4. **Address permission.** *Build → Permissions*: turn on **Device Address → Full Address**, then *Save*.
   This lets the skill start "how long to get to…" from your Echo's address.
5. **Test.** In the **Test** tab, set *Skill testing is enabled in* to **Development**, then type
   `ask google maps how long to get to Coventry`.
6. **Use it on your Echo.** With testing enabled, the skill is already on your account's Echo devices. In the
   Alexa app, open *More → Skills & Games → Your Skills → Dev → Google Maps → Settings* and allow **Device Address**.
   Check your Echo's address is set under *Devices → your Echo → Device Location*.

Your `settings.json` lives only in your private Alexa-hosted code. Don't commit a real one to this repo
(`.gitignore` excludes it).

## Setup: your own AWS Lambda (alternative)

### 1. Get a Google Maps API key (skip if you use the Demo Key)

1. Go to the [Google Cloud console](https://console.cloud.google.com/) and create a project, such as `alexa-maps`.
2. Turn on billing for the project. Google requires this, but you aren't charged within the free allowance.
3. Enable the **Routes API**: *APIs & Services → Library → "Routes API" → Enable*.
4. Create a key: *APIs & Services → Credentials → Create credentials → API key*.
5. **Restrict the key**: edit it, and under *API restrictions* choose *Restrict key* → **Routes API** only. Save.
6. **Cap usage so it stays free**: *APIs & Services → Routes API → Quotas*. Set the per-day request
   limit to **150**, which works out to about 4,500 a month, below the 5,000 free.
   Optionally also add a budget alert under *Billing → Budgets & alerts*.

Keep the key private. It goes only into the Lambda environment variables, never into code.

### 2. Create the Lambda function

1. Build the upload zip:
   ```bash
   ./scripts/build.sh
   ```
   This creates `dist/alexa-google-maps.zip`. The code uses only the Python standard library,
   so there are no packages to install.
2. In the [AWS console](https://console.aws.amazon.com/lambda), choose a region that supports Alexa:
   **US East (N. Virginia)** for North America, **EU (Ireland)** for the UK and Europe, or **US West (Oregon)** for Asia-Pacific.
3. *Create function → Author from scratch*, name it `GoogleMaps`, runtime **Python 3.12** or newer. Create.
4. *Code → Upload from → .zip file* → choose `dist/alexa-google-maps.zip`. The handler stays as `lambda_function.lambda_handler`.
5. *Configuration → General configuration → Edit*: set **Timeout** to **10 seconds**.
6. *Configuration → Environment variables*:

   | Key | Value |
   |---|---|
   | `GOOGLE_MAPS_API_KEY` | **Required.** Your key from step 1 |
   | `WORK_ADDRESS` | Your work address, needed for the commute questions |
   | `HOME_ADDRESS` | Optional. Used when the Echo's address isn't available |
   | `REGION_CODE` | Optional. Two-letter country such as `GB` or `US`, so "Cambridge" resolves to the right one |
   | `TRAVEL_MODE` | Optional. `DRIVE` (default), `TWO_WHEELER`, `WALK`, `BICYCLE` or `TRANSIT` |
   | `UNITS` | Optional. `IMPERIAL` or `METRIC`. Default: miles in GB/US, km elsewhere |
   | `SKILL_ID` | Optional but recommended. Your skill ID from step 3; requests from any other skill are rejected |

7. Copy the function's **ARN** from the top right of the page.

### 3. Create the Alexa skill

1. In the [Alexa developer console](https://developer.amazon.com/alexa/console/ask), choose *Create Skill*.
   Name it `Google Maps`, pick your language (for example English (UK)), model **Custom**, hosting **Provision your own**,
   template **Start from scratch**.
2. *Build → Interaction Model → JSON Editor*: paste the contents of
   `skill-package/interactionModels/custom/<your-locale>.json`, for example `en-GB.json`. Click *Save Model*, then *Build Model*.
3. *Build → Endpoint*: choose **AWS Lambda ARN** and paste the ARN from step 2. Copy **Your Skill ID** from this page, then save.
4. *Build → Permissions*: turn on **Device Address → Full Address**.
5. Back in Lambda: *Add trigger → Alexa → Alexa Skills Kit*, with **Skill ID verification** turned on, using the Skill ID.
   Also set the `SKILL_ID` environment variable to it.

If you prefer the [ASK CLI](https://developer.amazon.com/en-US/docs/alexa/smapi/quick-start-alexa-skills-kit-command-line-interface.html),
`skill-package/` is a complete skill package. Replace the endpoint ARN placeholder in `skill-package/skill.json` first.

### 4. Turn it on

1. In the Alexa app: *More → Skills & Games → Your Skills → Dev* → **Google Maps** → *Settings*, and allow **Device Address**.
   If you skip this, the skill sends a card asking for the permission, or uses `HOME_ADDRESS` instead.
2. Make sure your Echo's address is set in the Alexa app (*Devices → your Echo → Device Location*).
3. Test it in the developer console's *Test* tab (set testing to *Development*), or on your Echo.

The skill stays in development mode, available only on your own Amazon account. Don't submit it for certification:
Amazon won't certify a skill that uses Google's trademark as its name.

## Development

```bash
python3 -m pytest -q      # run the tests (needs pytest)
./scripts/build.sh        # build dist/alexa-google-maps.zip
```

Layout:

* `lambda/lambda_function.py`: Alexa request handling, intents and speech
* `lambda/google_routes.py`: a small Routes API client using only the standard library
* `skill-package/`: interaction models for en-US, en-GB, en-CA, en-AU and en-IN, plus the skill manifest
* `tests/`: unit tests, with Google and the Alexa address API mocked

## Troubleshooting

| Alexa says | Fix |
|---|---|
| "Google Maps rejected the request…" | Check `GOOGLE_MAPS_API_KEY` has no extra spaces, the Routes API is enabled, and the key's API restriction includes the Routes API. The full error is in the Lambda's CloudWatch logs. |
| "I need your address…" | Allow Device Address for the skill in the Alexa app, or set `HOME_ADDRESS`. |
| "…daily limit for this skill has been reached" | The key's daily quota is used up. It resets the next day. |
| "I couldn't find a route to…" | Add the town or postcode, or set `REGION_CODE`. |
| "There was a problem with the requested skill's response" | Check the logs (Alexa-hosted: *Code → CloudWatch Logs*; own Lambda: CloudWatch). If you set `SKILL_ID`, make sure it matches. Alexa-hosted: check `settings.json` is valid JSON and you clicked **Deploy**. |
