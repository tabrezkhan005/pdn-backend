# Accounts and paperwork (production)

Plain-language list of what the **school** should own and provide before a real go-live. The demo does **not** require these; production does.

---

## 1. Business identity

- Registered business / school entity name and address  
- PAN / GST (as applicable in India)  
- Authorized signatory who can approve vendor KYC  
- Bank account in the school’s name (for settlement)

## 2. Payments (e.g. Razorpay)

- Business verification / KYC completed with the gateway  
- Settlement account linked  
- Decision: which fee types are paid online vs desk-only  
- Webhook URL will point at the **API host** (not the Vercel site)  
- Soft launch with **test mode** first, then live keys under `config.settings.production` (fakes forbidden)

## 3. WhatsApp (Meta Cloud API)

- Meta Business Manager the school controls  
- WhatsApp Business phone number (not a personal chat app alone)  
- Display name approval  
- Message templates submitted for approval (OTP, fee reminder, class reminder, receipt, etc.)  
- Until templates are approved, email can still carry transactional notices

## 4. Email

- A domain the school owns (e.g. `perindevinatyalayam.com`)  
- DNS records for sending (SPF, DKIM, DMARC) via SES or another provider  
- From-address policy (`noreply@…` vs named office address)  
- Who receives enquiry / demo-booking alerts

## 5. Domain and hosting access

- School-owned domain DNS  
- Prefer school-owned **Railway**, **Vercel**, and **R2/S3** projects with staff invited — avoids lock-in to a personal freelancer account  
- Staging vs production project separation

## 6. Legal and privacy (get a lawyer’s review)

- Privacy policy, terms, refund policy pages (demo has draft banners — not legal advice)  
- Consent wording for enquiries, marketing, and **photos of children**  
- Who may publish gallery images; how withdrawals work  
- Retention periods for enquiries / messages  
- Data processing understanding if a vendor hosts the app

## 7. Consents and content before launch

- Guardian consents on file before publishing any child’s photo or identifiable name  
- Faculty bios and photos the school has rights to use  
- Course copy and fee overview text that match what the desk actually charges  
- Certificate wording and who is allowed to issue / revoke

## 8. People and process

- Named admin users (not shared passwords)  
- Who marks attendance daily  
- Who records offline cash/UPI  
- Who answers enquiries within SLA  
- Training session on portal + Django admin  

## 9. What you can defer

- Custom domain (can launch on `*.vercel.app` / `*.up.railway.app` briefly)  
- Fancy marketing pages beyond core courses/gallery  
- Full WhatsApp template set (start with email + 1–2 critical templates)

## 10. What you must not skip

- Production settings with **no** fake payment/comms flags  
- Real secrets (`DJANGO_SECRET_KEY`, `IP_HASH_KEY`, webhook secrets)  
- Object storage for media (Railway disk is ephemeral)  
- Consent discipline for minors on the public site  

---

When these are in motion, use `docs/DEMO_FAQ.md` for parent-facing explanations and `docs/DEPLOYMENT.md` / `docs/RAILWAY_CHECKLIST.md` for the technical cutover.
