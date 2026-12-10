import { Configuration, LogLevel } from "@azure/msal-browser";

const clientId = import.meta.env.VITE_ENTRA_CLIENT_ID || "00000000-0000-0000-0000-000000000000";
const tenantId = import.meta.env.VITE_ENTRA_TENANT_ID || "common";

export const apiScope =
  import.meta.env.VITE_ENTRA_API_SCOPE || `api://${clientId}/access_as_user`;

export const isEntraConfigured =
  Boolean(import.meta.env.VITE_ENTRA_CLIENT_ID) &&
  import.meta.env.VITE_ENTRA_CLIENT_ID !== "00000000-0000-0000-0000-000000000000";

export const msalConfig: Configuration = {
  auth: {
    clientId,
    authority: `https://login.microsoftonline.com/${tenantId}`,
    redirectUri: window.location.origin,
    postLogoutRedirectUri: window.location.origin,
  },
  cache: {
    cacheLocation: "sessionStorage",
    storeAuthStateInCookie: false,
  },
  system: {
    loggerOptions: {
      logLevel: LogLevel.Warning,
    },
  },
};

export const loginRequest = {
  scopes: ["openid", "profile", "email", apiScope],
};

export const apiTokenRequest = {
  scopes: [apiScope],
};
