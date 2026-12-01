import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { ParamMeta, Reading } from '../types'
import { chartRows, digitsFor, fmtNum, fmtTime, intervalsForParam, type Interval } from '../lib/format'

interface TrendChartProps {
  param: ParamMeta
  readings: Reading[]
  baseline?: number
  intervals: Interval[]
  sourceLabel: string
  isEmulator: boolean
  selectedEventId: number | null
}

function ChartTip(props: any) {
  const { active, payload, unit } = props
  if (!active || !payload || payload.length === 0) return null
  const row = payload[0].payload
  if (row.value == null) {
    return <div className="tip"><div className="muted">No value at this reading</div></div>
  }
  return (
    <div className="tip">
      <div className="muted small">{fmtTime(row.ts)}</div>
      <div className="tip-value">
        {fmtNum(row.value, digitsFor(unit))} <span className="muted small">{unit}</span>
      </div>
      <div className="muted small">quality: {row.quality}</div>
      {row.abnormal && <div className="tip-flag">flagged {row.abnormal}</div>}
    </div>
  )
}

export function TrendChart({
  param,
  readings,
  baseline,
  intervals,
  sourceLabel,
  isEmulator,
  selectedEventId,
}: TrendChartProps) {
  const rows = chartRows(readings, param.key)
  const relevant = intervalsForParam(intervals, param.key)
  const data = rows.map((row) => ({
    ...row,
    label: fmtTime(row.ts),
    abnormalValue: row.abnormal ? row.value : null,
  }))

  return (
    <figure className={`chart-card ${isEmulator ? 'chart-emulator' : 'chart-hardware'}`}>
      <figcaption>
        <span className="chart-title">{param.label}</span>
        <span className="muted small">({param.unit})</span>
        <span className={`src-tag ${isEmulator ? 'emulator' : 'hardware'}`}>{sourceLabel}</span>
      </figcaption>
      {data.length === 0 ? (
        <div className="chart-empty">No stored readings yet</div>
      ) : (
        <ResponsiveContainer width="100%" height={170}>
          <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
            <CartesianGrid stroke="var(--grid)" strokeDasharray="3 3" />
            <XAxis
              dataKey="ts"
              type="number"
              domain={['dataMin', 'dataMax']}
              tickFormatter={(value) => fmtTime(Number(value))}
              tick={{ fontSize: 10 }}
              stroke="var(--axis)"
            />
            <YAxis
              tick={{ fontSize: 10 }}
              stroke="var(--axis)"
              width={46}
              tickFormatter={(value) => fmtNum(value, digitsFor(param.unit))}
            />
            <Tooltip content={<ChartTip unit={param.unit} />} />
            {relevant.map((interval) => (
              <ReferenceArea
                key={interval.eventId}
                x1={interval.start}
                x2={interval.end}
                fill="var(--status-warning)"
                fillOpacity={interval.eventId === selectedEventId ? 0.28 : 0.12}
              />
            ))}
            {typeof baseline === 'number' && (
              <ReferenceLine y={baseline} stroke="var(--text-muted)" strokeDasharray="5 4" />
            )}
            <Line
              type="monotone"
              dataKey="value"
              stroke="var(--series-1)"
              strokeWidth={1.8}
              dot={false}
              connectNulls={false}
              isAnimationActive={false}
            />
            <Line
              type="monotone"
              dataKey="abnormalValue"
              stroke="none"
              dot={{ r: 3, fill: 'var(--status-critical)' }}
              connectNulls={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      )}
    </figure>
  )
}
