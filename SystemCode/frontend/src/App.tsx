import { Link, NavLink, Route, Routes, useParams } from 'react-router-dom';

function MeetingsPage() {
  return (
    <section>
      <h1>Meetings</h1>
      <p className="muted">Upload a recording or open an existing meeting.</p>
    </section>
  );
}

function MeetingPage() {
  const { meetingId } = useParams();
  return (
    <section>
      <h1>Meeting {meetingId}</h1>
    </section>
  );
}

function NotFound() {
  return (
    <section>
      <h1>Page not found</h1>
      <Link to="/">Back to meetings</Link>
    </section>
  );
}

export default function App() {
  return (
    <div className="app">
      <header className="app-header">
        <Link to="/" className="brand">MeetTrace</Link>
        <nav>
          <NavLink to="/" end>Meetings</NavLink>
        </nav>
      </header>
      <main className="app-main">
        <Routes>
          <Route path="/" element={<MeetingsPage />} />
          <Route path="/meetings/:meetingId" element={<MeetingPage />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </div>
  );
}
