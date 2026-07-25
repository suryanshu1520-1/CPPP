import { NextResponse } from 'next/server';
import { fetchR2Json } from '@/lib/r2';

export async function GET() {
  try {
    const stats = await fetchR2Json('macro_stats.json');
    return NextResponse.json(stats);
  } catch (error) {
    // Previously this returned invented figures (742000000000 total value,
    // 8874151 contracts, 7.8% single-bid) with success:true, so a data outage
    // was indistinguishable from real procurement statistics. On a deploy
    // missing public/data that is what the public would have read.
    //
    // A transparency tool must never manufacture the numbers it exists to
    // scrutinise. Fail visibly instead: the UI can render an outage state, but
    // it cannot be handed fiction it has no way to detect.
    console.error('macro-stats unavailable:', error);
    return NextResponse.json(
      {
        success: false,
        error: 'data_unavailable',
        message:
          'Procurement statistics are temporarily unavailable. No figures are shown rather than estimates.',
      },
      { status: 503 },
    );
  }
}
