import { useEffect, type ReactNode } from "react";

import { Layout } from "./components/Layout";
import { Admin } from "./pages/Admin";
import { Spinner } from "./components/ui";
import { match, navigate, useRoute } from "./lib/hooks";
import { useSession } from "./lib/session";
import { ClipJob } from "./pages/ClipJob";
import { ClipNew } from "./pages/ClipNew";
import { CreateNew } from "./pages/CreateNew";
import { CreateProject } from "./pages/CreateProject";
import { Dashboard } from "./pages/Dashboard";
import { Landing } from "./pages/Landing";
import { Login, Signup } from "./pages/Auth";

function Protected({ children }: { children: ReactNode }) {
  const { loggedIn, loading } = useSession();
  useEffect(() => {
    if (!loading && !loggedIn) navigate("/login");
  }, [loading, loggedIn]);
  if (!loggedIn) {
    return <div className="flex justify-center py-20 text-slate-500"><Spinner className="h-6 w-6" /></div>;
  }
  return <>{children}</>;
}

function NotFound() {
  return (
    <div className="py-20 text-center">
      <h1 className="text-2xl">Page not found</h1>
      <a href="#/" className="mt-4 inline-block font-semibold text-brand-700 underline">Go home</a>
    </div>
  );
}

export function App() {
  const route = useRoute();
  let page: ReactNode;
  let m: Record<string, string> | null;
  if (route === "") page = <Landing />;
  else if (route === "login") page = <Login />;
  else if (route === "signup") page = <Signup />;
  else if (route === "dashboard") page = <Protected><Dashboard /></Protected>;
  else if (route === "clip") page = <Protected><ClipNew /></Protected>;
  else if ((m = match("clip/:id", route))) page = <Protected><ClipJob id={Number(m.id)} key={m.id} /></Protected>;
  else if (route === "create") page = <Protected><CreateNew /></Protected>;
  else if ((m = match("create/:id", route))) page = <Protected><CreateProject id={Number(m.id)} key={m.id} /></Protected>;
  else if (route === "admin") page = <Protected><Admin /></Protected>;
  else page = <NotFound />;
  return <Layout>{page}</Layout>;
}
