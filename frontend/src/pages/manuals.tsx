import { useState } from "react";
import { useApi } from "../lib/api";
import { useSession } from "../lib/session";
import type { Manual } from "../lib/types";
import { Empty, PageHead, Panel, Query } from "../components/ui";
import { ManualDialog, ManualList, ManualSearch } from "../components/manuals";

export default function Manuals() {
  const { can } = useSession();
  const q = useApi<Manual[]>("/manuals"), [add, setAdd] = useState(false);
  return <><PageHead title="Manuals" sub="Search your machine manuals. Failure reports quote the page to check.">{can("engineer") && <button className="btn primary" onClick={() => setAdd(true)}>Add manual</button>}</PageHead>
    {!!q.data?.length && <ManualSearch />}
    <Panel title={q.data ? `${q.data.length} manual${q.data.length === 1 ? "" : "s"}` : "Manuals"}><Query q={q} empty={(d) => !d.length && <Empty title="No manuals yet" action={can("engineer") && <button className="btn" onClick={() => setAdd(true)}>Add manual</button>}>Add the PDF manual of a machine to search it here and have failure reports quote it.</Empty>}>{(d) => <ManualList items={d} />}</Query></Panel>
    {add && <ManualDialog onClose={() => setAdd(false)} />}</>;
}
