import MethodologyView from '@/components/MethodologyView';

export const metadata = {
  title: 'Methodology — Tender-Trace',
  description:
    'How Tender-Trace derives its indicators: data sources, formulas, publication gates, and the adjustment log.',
};

// The re-validation banner links here, so this route has to exist — without it
// every reader who follows "See methodology" gets a 404, which is the opposite
// of the transparency the banner is promising.
export default function MethodologyPage() {
  return (
    <main style={{ padding: '40px 20px', background: 'var(--bg-primary)', minHeight: '100vh' }}>
      <MethodologyView />
    </main>
  );
}
