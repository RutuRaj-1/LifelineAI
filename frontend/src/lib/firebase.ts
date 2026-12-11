import { initializeApp, getApps, getApp, FirebaseApp } from "firebase/app";
import { getAuth, GoogleAuthProvider, signInWithPopup } from "firebase/auth";

const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY,
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN,
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID,
  storageBucket: import.meta.env.VITE_FIREBASE_STORAGE_BUCKET,
  messagingSenderId: import.meta.env.VITE_FIREBASE_MESSAGING_SENDER_ID,
  appId: import.meta.env.VITE_FIREBASE_APP_ID,
};

export function isFirebaseAuthConfigured(): boolean {
  return Boolean(firebaseConfig.apiKey && firebaseConfig.authDomain && firebaseConfig.projectId && firebaseConfig.appId);
}

function getFirebaseApp(): FirebaseApp {
  if (!isFirebaseAuthConfigured()) {
    throw new Error("Firebase web authentication is not configured in frontend/.env.");
  }
  return getApps().length > 0 ? getApp() : initializeApp(firebaseConfig);
}

export async function signInWithGooglePopup(): Promise<{ idToken: string; email: string | null; displayName: string | null }> {
  const app = getFirebaseApp();
  const auth = getAuth(app);
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });
  const timeoutPromise = new Promise<never>((_, reject) =>
    window.setTimeout(() => reject(new Error("Google Sign-In popup timed out or was blocked by your browser. Allow popups for localhost and try again.")), 45000)
  );
  try {
    const cred = await Promise.race([signInWithPopup(auth, provider), timeoutPromise]);
    const idToken = await cred.user.getIdToken();
    return {
      idToken,
      email: cred.user.email,
      displayName: cred.user.displayName,
    };
  } catch (err: any) {
    const code = err?.code as string | undefined;
    if (code === "auth/popup-blocked") {
      throw new Error("Your browser blocked the Google Sign-In popup. Allow popups for this site and click again.");
    }
    if (code === "auth/popup-closed-by-user" || code === "auth/cancelled-popup-request") {
      throw new Error("Google Sign-In popup was closed before finishing sign in.");
    }
    throw err;
  }
}
