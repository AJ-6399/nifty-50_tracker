import { createContext, useContext, useEffect, useState } from "react";
import { forgetAnswers, send, whenLoggedOut } from "./lib.js";

const Session = createContext(null);
export const useSession = () => useContext(Session);

/** Knows who is logged in. The server checks every request itself; this only decides what to show. */
export function SessionProvider({ children }) {
  const [state, setState] = useState({ loading: true });
  const become = (answer) => { forgetAnswers(); setState(answer); };  // the next person must not see kept answers
  const load = () => { setState({ loading: true }); send("GET", "/api/session").then(become, (error) => setState({ error })); };
  useEffect(() => {
    whenLoggedOut(() => become({ user: null, ready: true, ended: true }));
    load();
  }, []);
  const session = {
    ...state, retry: load, admin: state.user?.role === "admin",
    logIn: async (name, password) => become(await send("POST", "/api/session", { name, password })),
    logOut: async () => become(await send("DELETE", "/api/session")),
  };
  return <Session value={session}>{children}</Session>;
}
