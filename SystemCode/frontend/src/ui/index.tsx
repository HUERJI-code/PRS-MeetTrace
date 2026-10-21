// Shared UI primitives. Pages compose these and add layout only, so colors,
// spacing and motion stay identical everywhere.
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, Info, Loader2, type LucideIcon } from 'lucide-react';
import { motion, useReducedMotion } from 'motion/react';

export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';

const toneClass = (tone: Tone) => (tone === 'neutral' ? '' : `tone-${tone}`);

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'ghost';
  icon?: LucideIcon;
};

export function Button({ variant = 'secondary', icon: Icon, className = '', children, type = 'button', ...rest }: ButtonProps) {
  return (
    <button type={type} className={`button button-${variant} ${className}`.trim()} {...rest}>
      {Icon && <Icon size={16} aria-hidden />}
      {children}
    </button>
  );
}

export function Card({ title, actions, flush = false, className = '', label, children }:
  { title?: ReactNode; actions?: ReactNode; flush?: boolean; className?: string; label?: string; children: ReactNode }) {
  return (
    <section className={`card ${flush ? 'card-flush' : ''} ${className}`.replace(/\s+/g, ' ').trim()} aria-label={label}>
      {(title || actions) && (
        <div className="card-header">
          {title && <h2>{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function Badge({ tone = 'neutral', title, children }: { tone?: Tone; title?: string; children: ReactNode }) {
  return <span className={`badge ${toneClass(tone)}`.trim()} title={title}>{children}</span>;
}

const BANNER_ICONS: Record<Tone, LucideIcon> = {
  neutral: Info, info: Info, success: CheckCircle2, warning: AlertTriangle, danger: AlertCircle,
};

export function Banner({ tone = 'info', children }: { tone?: Tone; children: ReactNode }) {
  const Icon = BANNER_ICONS[tone];
  return (
    <div className={`banner ${toneClass(tone)}`.trim()} role={tone === 'danger' ? 'alert' : 'status'}>
      <Icon size={16} aria-hidden />
      <p>{children}</p>
    </div>
  );
}

export function Spinner({ label = 'Loading' }: { label?: string }) {
  return <Loader2 size={16} className="spinner" aria-label={label} role="img" />;
}

export function EmptyState({ icon: Icon, title, children }: { icon: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <Icon size={28} aria-hidden />
      <strong>{title}</strong>
      {children && <div className="subtle">{children}</div>}
    </div>
  );
}

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {description && <p className="muted">{description}</p>}
      </div>
      {actions}
    </header>
  );
}

/** The single entrance animation used across pages: short fade and lift, off under reduced motion. */
export function FadeIn({ children, delay = 0 }: { children: ReactNode; delay?: number }) {
  const reduce = useReducedMotion();
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.22, ease: [0.2, 0.7, 0.2, 1], delay }}
    >
      {children}
    </motion.div>
  );
}
