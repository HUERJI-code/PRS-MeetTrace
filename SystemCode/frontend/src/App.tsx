import { Link, NavLink, Route, Routes } from 'react-router-dom';
import { AudioLines, FileQuestion } from 'lucide-react';
import MeetingPage from './pages/MeetingPage';
import MeetingsPage from './pages/MeetingsPage';
import { Card, EmptyState } from './ui';

function NotFound() {
  return (
    <Card>
      <EmptyState icon={FileQuestion} title="Page not found">
        <Link to="/">Back to meetings</Link>
      </EmptyState>
    </Card>
  );
}

export default function App() {
  return (
    <>
      <header className="app-header">
        <Link to="/" className="brand"><AudioLines size={20} aria-hidden />MeetTrace</Link>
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
    </>
  );
}
