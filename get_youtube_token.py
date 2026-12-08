"""Run this on YOUR computer (not on GitHub) to make a new YouTube login token.

1. Put client_secrets.json (OAuth client of type "Desktop app", from Google Cloud Console)
   in the same folder as this file.
2. Run:  python get_youtube_token.py
3. A browser opens. Log in with the Google account that owns the YouTube channel
   (choose the right channel if you have several) and allow access.
4. The token is saved in token.json and printed. Copy the WHOLE text into the GitHub secret
   YT_TOKEN_JSON (Settings -> Secrets and variables -> Actions).
Never share token.json or client_secrets.json, and never commit them (.gitignore blocks them).
"""
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def main():
    flow = InstalledAppFlow.from_client_secrets_file("client_secrets.json", SCOPES)
    # offline + consent = Google must give us a refresh token
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not creds.refresh_token:
        raise SystemExit("No refresh token received. Remove the app at "
                         "https://myaccount.google.com/permissions and run this again.")
    token_json = creds.to_json()
    with open("token.json", "w", encoding="utf-8") as f:
        f.write(token_json)
    print("\nSaved token.json. Copy everything between the lines into the GitHub secret YT_TOKEN_JSON:\n")
    print("-" * 60)
    print(token_json)
    print("-" * 60)


if __name__ == "__main__":
    main()
