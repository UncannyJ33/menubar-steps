# menubar-steps

Your WHOOP step count in the macOS menu bar, so you can see at a glance how far
you are from 10,000. A small [SwiftBar](https://github.com/swiftbar/SwiftBar)
plugin in plain Python.

This is an unofficial project with no affiliation to WHOOP.

<!-- Screenshot placeholder: menu bar and dropdown -->

The dropdown shows the percent of your goal, the steps remaining, **Refresh now**
and **Sign in again**. The count refreshes every 10 minutes.

## Requirements

- macOS 11 or later
- [Homebrew](https://brew.sh)
- Apple's Command Line Tools, for `/usr/bin/python3` (`xcode-select --install`)
- A WHOOP membership and a strap that counts steps

## Create your WHOOP developer app

You use your own app, so your data goes straight from WHOOP to your Mac.

1. Go to <https://developer-dashboard.whoop.com/apps/create>.
2. Select the scope `read:cycles`, plus `offline` if it is listed.
3. Set the redirect URL to exactly `http://localhost:8080/callback`.
4. For the privacy policy URL, use
   <https://github.com/UncannyJ33/menubar-steps/blob/main/PRIVACY.md>.
5. Enter your own contact email.

Keep the client ID and client secret private. Never share or commit them.

## Install

1. `brew install swiftbar`
2. Open SwiftBar once and choose a plugin folder.
3. Clone this repo outside that folder:

   ```sh
   git clone https://github.com/UncannyJ33/menubar-steps.git ~/menubar-steps
   ```

4. Link only the plugin into the folder, replacing the path with yours:

   ```sh
   ln -s ~/menubar-steps/steps.10m.py "/path/to/your/plugin folder/"
   ```

Do not put the repo in the plugin folder: SwiftBar tries to run everything there.

## Sign in

```sh
~/menubar-steps/setup.py
```

Enter the client ID and secret (input is hidden), then approve access in the
browser. The script prints your step count; compare it with the WHOOP app. Then
choose **Refresh now** in the menu bar. The credentials and tokens are stored in
your Keychain.

## Change the goal

Edit `~/menubar-steps/config.json`:

```json
{"goal": 8000}
```

## How the count behaves

- It lags, because the strap syncs through your phone. Open the WHOOP app to sync.
- It follows WHOOP's wake-to-wake cycle, so it starts over when you wake up, not
  at midnight.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| A dash | Open the menu for the reason: no step data yet, or a network or WHOOP error. |
| **Sign in** | Choose **Sign in** in the menu, or run `setup.py`. |
| **Sign in** does not open Terminal | In System Settings, under Privacy & Security, allow SwiftBar in Automation and Accessibility, or run `setup.py` yourself. |
| Port 8080 is already in use | Quit whatever is using it (`lsof -i :8080`) and run `setup.py` again. |
| WHOOP shows a redirect URI error | The redirect URL in your WHOOP app must be exactly `http://localhost:8080/callback`. |
| The count is behind | Open the WHOOP app to sync, then choose **Refresh now**. |

## Uninstall

1. Delete the `steps.10m.py` link from your SwiftBar plugin folder.
2. Remove the Keychain items:

   ```sh
   security delete-generic-password -s menubar-steps -a client
   security delete-generic-password -s menubar-steps -a tokens
   ```

3. Delete the folders:

   ```sh
   rm -rf ~/menubar-steps ~/Library/Application\ Support/menubar-steps
   ```

4. Revoke the app's access in your WHOOP account.

## Privacy and license

[Privacy policy](PRIVACY.md). [MIT license](LICENSE).
