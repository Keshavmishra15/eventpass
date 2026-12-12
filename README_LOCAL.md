# EventPass – run locally (no AWS)

## Chalane ka tarika

**Windows:** double-click `run-local.bat`  → browser me `http://localhost:8000`
**Mac/Linux:** `./run-local.sh`

Pehli baar libraries install hongi (internet chahiye), uske baad sab offline chalta hai.
Fresh start (saara data wipe + demo data wapas): `run-local.bat reset`

## Login (email + password) – role ke hisaab se apna dashboard khulta hai

| Role | Email | Password |
|---|---|---|
| Organiser | organiser@example.com | Organiser@123 |
| Volunteer | volunteer@example.com | Volunteer@123 |
| Attendee | a1@example.com … a7@example.com (Asha, Ravi, Meena…) | Attendee@123 |

- Har role ko sirf apne pages dikhte hain (menu bhi role ke hisaab se). Doosre role ka page URL se kholne pe wapas apne dashboard pe bhej diya jata hai, aur API bhi 403 deti hai.
- **Organiser** menu: Overview, Events, Attendees, Attendance, Scanner, Users.
- **Volunteer** menu: Assigned events, QR scanner, Attendance.
- **Attendee** menu: My pass, My events, Attendance history.
- Naya **Attendee** login page se khud sign up kar sakta hai. **Volunteer / Organiser** account sirf organiser banata hai: *Users* page → Create account (phir Events page se volunteer ko event assign karo).

Ek "Demo Event (Archathon)" roz aaj ki date ke saath auto-ready rehta hai (hamesha *Ongoing*), 7 attendees registered, volunteer assigned.

## Demo flow (2 minute)
1. Browser tab 1: Attendee `Asha` → QR pass dikhao.
2. Tab 2 (alag browser / incognito): Volunteer → Scanner → Entry (camera se QR scan, ya "Manual" me `A1`/`A2` type karo).
3. Dobara scan → "already checked in" (red). Lunch / Kit → pehle entry zaroori, ek hi baar claim.
4. Organiser dashboard → live stats (10 sec me refresh), Attendance sheet.

Camera `localhost` pe chalta hai. Phone se scan karna ho to HTTPS chahiye – uske liye laptop pe hi demo karo.

## Phone se chalana (same hotspot / Wi-Fi)

1. Laptop aur phone **ek hi hotspot/Wi-Fi** pe hon. `run-local.bat` chalao – black window me phone ke links print hote hain:
   - `http://192.168.x.x:8000` → phone pe app dikhega (camera scan ko chhodke sab).
   - `https://192.168.x.x:8443` → **camera scanner ke liye ye wala kholo.** Browser "not private/not secure" warning dega (self-signed certificate hai) → **Advanced → Proceed** dabao. Ek baar karna hai.
2. Pehli baar Windows firewall poochega "Allow Python?" → **Private networks** pe **Allow access** karo. (Nahi aaya / phone connect nahi ho raha: Windows Defender Firewall → Allow an app → Python tick karo.)
3. Phone me wahi email/password se login karo. Phone pe volunteer ka scanner aur laptop pe attendee ka QR (ya ulta) – demo ke liye best.
4. Laptop hotspot ban raha ho to laptop ka IP aksar `192.168.137.1` hota hai; phone hotspot ho to laptop ka IP `ipconfig` me "Wireless LAN adapter" ke neeche IPv4 dekho. Window me jo link print hua wahi use karo.

Camera allow karne ka popup aaye to **Allow** dabao. Camera na chale to Scanner page ke manual box me attendee ID (jaise `A1`) daal ke bhi verify ho jata hai.

## Kaise bana hai
- `localdev/server.py` – **asli `lambda/app.py` bina badle** chalata hai; DynamoDB ki jagah `moto` (in-memory fake DynamoDB), data `data/local_db.json` me save hota hai. Cognito ki jagah simple local sign-in. `web/` bhi isi port se serve hota hai, API `/api` pe.
- `web/config.js` → `MODE: "local"`.

## Wapas AWS lagana ho to
1. `README_AWS.md` follow karke `template.yaml` deploy karo (`sam build && sam deploy --guided`).
2. `web/config.js` me `MODE: "aws"`, `API_BASE`, `COGNITO_DOMAIN`, `COGNITO_CLIENT_ID` bharo.
3. Frontend S3/CloudFront pe daalo (ya `run-aws-frontend.bat`).
Lambda / template / frontend code dono modes me wahi hai – kuch dobara likhna nahi padega.

## Is process me Lambda me 2 fix kiye (AWS pe bhi kaam aayenge)
- Transactions (`register_attendee`, `scan`) `TABLE.meta.client` use kar rahe the jo Python types ko auto-encode karta hai, jabki code khud `{"S": ...}` bana ke bhej raha tha → double encoding, AWS pe bhi fail hota. Ab low-level `boto3.client("dynamodb")` (`DDB`) use hota hai.
- `cognito:groups` claim kabhi `"[Organiser]"` string me aata hai; parsing ab dono formats handle karti hai.
- `requirements.txt` me `tzdata` add kiya (Windows pe `ZoneInfo("Asia/Kolkata")` ke bina crash karta hai).

*Local mode sirf demo/dev ke liye hai – local sign-in secure nahi hai, public internet pe expose mat karna.*
