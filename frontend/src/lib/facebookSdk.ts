/** Facebook JS SDK, loaded only when someone actually clicks Connect.
 *
 * Deliberately not in index.html. That would put a Meta script — and its
 * cookies — on every page of the app for every visitor, including people who
 * will never touch this feature, and it would run before the CSP has any
 * reason to allow it. Loading on demand keeps the cost with the one screen
 * that needs it.
 *
 * The App ID comes from the server rather than a build-time env var, so a
 * deployment that has not configured Facebook simply never offers the button
 * instead of shipping a broken one.
 */

declare global {
  interface Window {
    FB?: any;
    fbAsyncInit?: () => void;
  }
}

const SDK_ID = 'facebook-jssdk';
let loading: Promise<void> | null = null;

/** These three are what App Review must approve for other people's Pages.
 *  - pages_show_list      list the Pages they admin, so they can pick one
 *  - pages_messaging      send replies, and subscribe the Page to our webhook
 *  - pages_read_engagement read the Page's NAME; without it a connected Page
 *                          displays as a bare numeric id, which looks broken */
export const PAGE_SCOPES = 'pages_show_list,pages_messaging,pages_read_engagement';

export function loadFacebookSdk(appId: string, version = 'v21.0'): Promise<void> {
  if (window.FB) return Promise.resolve();
  if (loading) return loading;

  loading = new Promise<void>((resolve, reject) => {
    window.fbAsyncInit = () => {
      try {
        window.FB.init({ appId, cookie: false, xfbml: false, version });
        resolve();
      } catch (e) {
        reject(e);
      }
    };

    if (document.getElementById(SDK_ID)) return;   // already in flight
    const script = document.createElement('script');
    script.id = SDK_ID;
    script.src = `https://connect.facebook.net/en_US/sdk.js`;
    script.async = true;
    script.defer = true;
    script.crossOrigin = 'anonymous';
    script.onerror = () => reject(new Error('Could not load Facebook.'));
    document.head.appendChild(script);
  });

  return loading;
}

export type FbLoginResult = { token: string } | { error: string };

/** Ask for the Page permissions and hand back a short-lived USER token.
 *
 * The token goes straight to our server, which exchanges it for per-Page
 * tokens. It is never stored in the browser and never reaches localStorage —
 * a leaked user token would let someone message every Page that person admins.
 */
export function loginForPages(): Promise<FbLoginResult> {
  return new Promise((resolve) => {
    if (!window.FB) return resolve({ error: 'Facebook is not loaded yet.' });
    window.FB.login(
      (response: any) => {
        const token = response?.authResponse?.accessToken;
        if (!token) {
          // Closing the popup is not a failure worth shouting about — it is
          // usually someone deciding to read the permissions first.
          return resolve({ error: response?.status === 'unknown'
            ? 'cancelled'
            : 'Facebook did not grant access. Please try again.' });
        }
        resolve({ token });
      },
      { scope: PAGE_SCOPES, return_scopes: true },
    );
  });
}
