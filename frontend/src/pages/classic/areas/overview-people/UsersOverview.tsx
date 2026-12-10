import ClassicBar from "../../components/ClassicBar";
import ClassicDonut from "../../components/ClassicDonut";
import ClassicPage from "../../components/ClassicPage";
import KpiCard from "../../components/KpiCard";
import NotAvailable from "../../components/NotAvailable";
import { BASE, type MeasureTop, num, PageState, type UnavailableMeasure, useApi } from "./lib";

interface Measures {
  measures: MeasureTop[];
  unavailable: UnavailableMeasure[];
}

interface Facets {
  totals: { users: number; members: number; guests: number };
}

interface Extras {
  summary: { photo_present: number; photo_none: number; photo_skipped: number; photo_error: number };
}

export default function UsersOverview() {
  const measures = useApi<Measures>(`${BASE}/people/measures`);
  const facets = useApi<Facets>("/inventory/users/facets");
  const extras = useApi<Extras>("/inventory/profile-extras?page_size=1");
  if (!measures.data) return <PageState loading={measures.loading} error={measures.error} />;

  const photo = extras.data?.summary;
  const photoData = photo
    ? [
        { name: "Has a photo", value: photo.photo_present },
        { name: "No photo", value: photo.photo_none },
        { name: "Not checked", value: photo.photo_skipped + photo.photo_error },
      ].filter((d) => d.value > 0)
    : [];

  return (
    <ClassicPage
      title="Users overview"
      subtitle="Who has the most of each thing, top ten per chart. Open a person from Users by manager or the user details page."
    >
      <KpiCard
        label="Total users" value={num(facets.data?.totals.users)} className="col-span-12 sm:col-span-6 xl:col-span-3"
        hint={facets.data ? `${num(facets.data.totals.members)} members and ${num(facets.data.totals.guests)} guests` : undefined}
        drill={{ slug: "user-details", label: "Look up a person" }}
      />
      {photoData.length > 0 ? (
        <ClassicDonut
          title="Profile photos" className="col-span-12 md:col-span-6 xl:col-span-4" valueLabel="Users" data={photoData}
          subtitle="Licensed member users"
        />
      ) : (
        <NotAvailable
          title="Profile photos" className="col-span-12 md:col-span-6 xl:col-span-4" missing="Whether each person has a profile photo"
          why="Needs the ProfilePhoto.Read.All permission on the users.profile_extras collector."
        />
      )}
      {measures.data.measures.map((m) =>
        m.available ? (
          <ClassicBar
            key={m.key} title={m.label} className="col-span-12 md:col-span-6 xl:col-span-4" valueLabel={m.unit === "GB" ? "GB" : "Count"}
            subtitle={`${num(m.users_with)} ${m.users_with === 1 ? "person" : "people"} with any, ${num(m.total)} in total`}
            data={m.top.map((p) => ({ name: p.name, value: p.value }))}
          />
        ) : (
          <NotAvailable
            key={m.key} title={m.label} className="col-span-12 md:col-span-6 xl:col-span-4"
            missing={m.label} why={m.reason ?? "Not collected yet."}
          />
        ),
      )}
      {measures.data.unavailable.map((u) => (
        <NotAvailable key={u.key} title={u.label} className="col-span-12 md:col-span-6 xl:col-span-4" missing={u.missing} why={u.why} />
      ))}
    </ClassicPage>
  );
}
