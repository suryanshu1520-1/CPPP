import { NextResponse } from 'next/server';
import { fetchR2Json } from '@/lib/r2';

function buildEmptyScorecard(org) {
  return {
    success: true,
    org,
    hhi: {
      success: true,
      org,
      hhi: 0,
      totalValue: 0,
      concentration: 'highly_unconcentrated',
      riskLevel: 'low',
      vendors: [],
    },
    bidsDistribution: {
      success: true,
      org,
      data: [],
    },
    scatterplot: {
      success: true,
      org,
      anomaliesCount: 0,
      normalCount: 0,
      data: [],
    },
  };
}

export async function GET(request) {
  try {
    const { searchParams } = new URL(request.url);
    const org = searchParams.get('org') || '';

    if (!org) {
      return NextResponse.json(
        {
          success: false,
          error: "Missing required parameter: 'org'",
        },
        { status: 400 }
      );
    }

    const safeOrgName = org.replace(/\//g, '_').replace(/\\/g, '_');
    try {
      const orgProfile = await fetchR2Json(`orgs/${safeOrgName}.json`);

      const hhi = orgProfile.summary?.hhi || 0;
      const totalValue = orgProfile.summary?.value || 0;
      const vendors = orgProfile.vendors || [];

      let concentration = 'highly_unconcentrated';
      let riskLevel = 'low';
      if (hhi > 2500) {
        concentration = 'highly_concentrated';
        riskLevel = 'high';
      } else if (hhi >= 1500) {
        concentration = 'moderately_concentrated';
        riskLevel = 'medium';
      }

      const scatterData = orgProfile.scatterplot || [];
      const anomaliesCount = scatterData.filter((d) => d.isAnomaly === 1).length;

      return NextResponse.json({
        success: true,
        org,
        hhi: {
          success: true,
          org,
          hhi,
          totalValue,
          concentration,
          riskLevel,
          vendors: vendors.slice(0, 10),
        },
        bidsDistribution: {
          success: true,
          org,
          data: orgProfile.bidsDistribution || [],
        },
        scatterplot: {
          success: true,
          org,
          anomaliesCount,
          normalCount: scatterData.length - anomaliesCount,
          data: scatterData,
        },
      });
    } catch (e) {
      console.warn(`Org profile not found for ${org}, returning empty scorecard.`, e);
      return NextResponse.json(buildEmptyScorecard(org));
    }
  } catch (error) {
    console.error('Error in org-scorecard API:', error);
    return NextResponse.json(
      {
        success: false,
        message: 'Error fetching organization scorecard data.',
        hhi: {
          success: false,
          hhi: 0,
          totalValue: 0,
          concentration: 'highly_unconcentrated',
          riskLevel: 'low',
          vendors: [],
        },
        bidsDistribution: {
          success: false,
          data: [],
        },
        scatterplot: {
          success: false,
          anomaliesCount: 0,
          normalCount: 0,
          data: [],
        },
      },
      { status: 500 }
    );
  }
}
