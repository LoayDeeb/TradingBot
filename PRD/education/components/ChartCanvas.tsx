'use client'

import { useEffect, useRef, useState, useCallback, useMemo } from 'react'
import { createChart, CandlestickData, Time, ColorType, CandlestickSeries, IChartApi, ISeriesApi, UTCTimestamp } from 'lightweight-charts'

export interface Rectangle {
  id: string
  time1: number
  time2: number
  price1: number
  price2: number
  color: string
}

export interface HorizontalLine {
  id: string
  price: number
  color: string
  label: string
}

interface ChartCanvasProps {
  data: CandlestickData<Time>[]
  height?: number
  onDrawingsChange?: (rectangles: Rectangle[], lines: HorizontalLine[]) => void
  interactive?: boolean
}

type DrawingMode = 'none' | 'rectangle' | 'horizontal-line'

const toTimestamp = (time: Time): UTCTimestamp | null => {
  if (typeof time === 'number') {
    return time as UTCTimestamp
  }
  if (typeof time === 'string') {
    const parsed = new Date(time)
    if (Number.isNaN(parsed.getTime())) {
      return null
    }
    return Math.floor(parsed.getTime() / 1000) as UTCTimestamp
  }
  if (time && typeof time === 'object' && 'year' in time) {
    const parsed = new Date(Date.UTC(time.year, time.month - 1, time.day))
    return Math.floor(parsed.getTime() / 1000) as UTCTimestamp
  }
  return null
}

export default function ChartCanvas({
  data,
  height = 500,
  onDrawingsChange,
  interactive = true,
}: ChartCanvasProps) {
  const chartContainerRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const seriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null)
  const intervalRef = useRef<NodeJS.Timeout | null>(null)
  // Ref to hold latest redrawCanvas function to avoid stale closures in event handlers
  const redrawCanvasRef = useRef<() => void>(() => {})
  // Track mounted state to prevent state updates after unmount
  const isMountedRef = useRef(true)
  
  const [drawingMode, setDrawingMode] = useState<DrawingMode>('none')
  const [rectangles, setRectangles] = useState<Rectangle[]>([])
  const [horizontalLines, setHorizontalLines] = useState<HorizontalLine[]>([])
  const [isDrawing, setIsDrawing] = useState(false)
  const [startPoint, setStartPoint] = useState<{ time: number; price: number } | null>(null)
  const [currentPoint, setCurrentPoint] = useState<{ time: number; price: number } | null>(null)

  // Replay mode state
  const [isReplayMode, setIsReplayMode] = useState(false)
  const [currentCandle, setCurrentCandle] = useState(0)
  const [isPlaying, setIsPlaying] = useState(false)
  const [playSpeed, setPlaySpeed] = useState(1) // 1x, 2x, 4x

  const normalizedData = useMemo(() => {
    return (data || [])
      .map((candle) => {
        const timestamp = toTimestamp(candle.time)
        if (timestamp === null) {
          return null
        }
        return { ...candle, time: timestamp }
      })
      .filter((candle): candle is CandlestickData<UTCTimestamp> => candle !== null)
  }, [data])

  const dataLength = normalizedData.length
  // Ref to track data length for interval callback to avoid stale closure
  const dataLengthRef = useRef(dataLength)
  dataLengthRef.current = dataLength

  // Notify parent of drawing changes
  useEffect(() => {
    if (onDrawingsChange) {
      onDrawingsChange(rectangles, horizontalLines)
    }
  }, [rectangles, horizontalLines, onDrawingsChange])

  // Initialize chart once on mount or height change - NOT on data change
  // Data updates are handled by the separate useEffect below
  useEffect(() => {
    if (!chartContainerRef.current) return

    const chart = createChart(chartContainerRef.current, {
      width: chartContainerRef.current.clientWidth,
      height,
      layout: {
        background: { type: ColorType.Solid, color: '#1a1a1a' },
        textColor: '#d1d4dc',
      },
      grid: {
        vertLines: { color: '#2b2b2b' },
        horzLines: { color: '#2b2b2b' },
      },
      crosshair: {
        mode: 1,
      },
      rightPriceScale: {
        borderColor: '#485c7b',
      },
      timeScale: {
        borderColor: '#485c7b',
        timeVisible: true,
        secondsVisible: false,
      },
    })

    chartRef.current = chart

    const candlestickSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#26a69a',
      downColor: '#ef5350',
      borderVisible: false,
      wickUpColor: '#26a69a',
      wickDownColor: '#ef5350',
    })

    seriesRef.current = candlestickSeries

    // Initial data load is handled by the data update effect below

    // Create overlay canvas for drawings
    const canvas = document.createElement('canvas')
    canvas.style.position = 'absolute'
    canvas.style.top = '0'
    canvas.style.left = '0'
    canvas.style.pointerEvents = 'none'
    canvas.width = chartContainerRef.current.clientWidth
    canvas.height = height
    chartContainerRef.current.style.position = 'relative'
    chartContainerRef.current.appendChild(canvas)
    canvasRef.current = canvas

    const handleResize = () => {
      if (chartContainerRef.current) {
        const newWidth = chartContainerRef.current.clientWidth
        chart.applyOptions({
          width: newWidth,
        })
        if (canvasRef.current) {
          canvasRef.current.width = newWidth
          // Use ref to get the latest redrawCanvas function to avoid stale closure
          redrawCanvasRef.current()
        }
      }
    }

    window.addEventListener('resize', handleResize)

    return () => {
      window.removeEventListener('resize', handleResize)
      chart.remove()
      chartRef.current = null
      seriesRef.current = null
      // Clean up the overlay canvas to prevent memory leaks
      if (canvasRef.current && canvasRef.current.parentNode) {
        canvasRef.current.parentNode.removeChild(canvasRef.current)
        canvasRef.current = null
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [height]) // Only recreate chart on height change, not data change

  // Update visible data when data, replay mode, or currentCandle changes (without recreating chart)
  // This is the primary data update effect - handles both initial load and updates
  const prevDataLengthRef = useRef(0)
  useEffect(() => {
    if (!seriesRef.current || !chartRef.current || normalizedData.length === 0) return

    const visibleData = isReplayMode ? normalizedData.slice(0, currentCandle + 1) : normalizedData
    seriesRef.current.setData(visibleData)
    
    // Fit content on initial data load or when data length changes significantly
    // This ensures the chart is properly scaled when first rendered
    if (prevDataLengthRef.current === 0 || 
        Math.abs(prevDataLengthRef.current - normalizedData.length) > 10) {
      chartRef.current.timeScale().fitContent()
    }
    prevDataLengthRef.current = normalizedData.length
  }, [normalizedData, isReplayMode, currentCandle])

  // Clamp replay index when data length changes to avoid out-of-range state.
  useEffect(() => {
    if (!isReplayMode) return
    if (dataLength === 0) {
      if (currentCandle !== 0) {
        setCurrentCandle(0)
      }
      return
    }
    if (currentCandle > dataLength - 1) {
      setCurrentCandle(dataLength - 1)
    }
  }, [dataLength, currentCandle, isReplayMode])

  // Redraw canvas when drawings change or chart state updates
  useEffect(() => {
    redrawCanvas()
    // Note: redrawCanvas is intentionally not in deps array as it changes every render
    // The state dependencies ensure this effect runs when needed
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rectangles, horizontalLines, isDrawing, startPoint, currentPoint, drawingMode])

  // Track mounted state for cleanup
  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  // Auto-play effect with proper cleanup
  useEffect(() => {
    // Clear any existing interval first to prevent duplicates
    if (intervalRef.current) {
      clearInterval(intervalRef.current)
      intervalRef.current = null
    }

    if (isPlaying && isReplayMode && dataLength > 0) {
      const delay = 1000 / playSpeed // 1x = 1000ms, 2x = 500ms, 4x = 250ms
      intervalRef.current = setInterval(() => {
        // Guard against state updates on unmounted component
        if (!isMountedRef.current) return

        setCurrentCandle(prev => {
          // Use ref to get current data length, avoiding stale closure
          const currentDataLength = dataLengthRef.current
          if (prev >= currentDataLength - 1) {
            if (isMountedRef.current) {
              setIsPlaying(false)
            }
            return prev
          }
          return prev + 1
        })
      }, delay)
    }

    // Cleanup function - always runs before next effect or unmount
    return () => {
      if (intervalRef.current) {
        clearInterval(intervalRef.current)
        intervalRef.current = null
      }
    }
    // Note: dataLength excluded from deps - we use dataLengthRef.current in the callback
    // to avoid recreating interval on every data change
  }, [isPlaying, isReplayMode, playSpeed])

  const redrawCanvas = useCallback(() => {
    if (!canvasRef.current || !chartRef.current || !seriesRef.current) return

    const canvas = canvasRef.current
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    ctx.clearRect(0, 0, canvas.width, canvas.height)

    // Draw rectangles
    rectangles.forEach(rect => {
      const x1 = chartRef.current!.timeScale().timeToCoordinate(rect.time1 as Time)
      const x2 = chartRef.current!.timeScale().timeToCoordinate(rect.time2 as Time)
      const y1 = seriesRef.current!.priceToCoordinate(rect.price1)
      const y2 = seriesRef.current!.priceToCoordinate(rect.price2)

      if (x1 !== null && x2 !== null && y1 !== null && y2 !== null) {
        ctx.fillStyle = rect.color
        ctx.fillRect(x1, y1, x2 - x1, y2 - y1)
        ctx.strokeStyle = rect.color.replace('0.2', '0.8')
        ctx.lineWidth = 2
        ctx.strokeRect(x1, y1, x2 - x1, y2 - y1)
      }
    })

    // Draw horizontal lines
    horizontalLines.forEach(line => {
      const y = seriesRef.current!.priceToCoordinate(line.price)
      if (y !== null) {
        ctx.strokeStyle = line.color
        ctx.lineWidth = 2
        ctx.setLineDash([5, 5])
        ctx.beginPath()
        ctx.moveTo(0, y)
        ctx.lineTo(canvas.width, y)
        ctx.stroke()
        ctx.setLineDash([])

        // Draw label
        ctx.fillStyle = line.color
        ctx.font = '12px sans-serif'
        ctx.fillText(line.label, 5, y - 5)
      }
    })

    // Draw preview while drawing
    if (isDrawing && startPoint && currentPoint) {
      if (drawingMode === 'rectangle') {
        const x1 = chartRef.current!.timeScale().timeToCoordinate(startPoint.time as Time)
        const x2 = chartRef.current!.timeScale().timeToCoordinate(currentPoint.time as Time)
        const y1 = seriesRef.current!.priceToCoordinate(startPoint.price)
        const y2 = seriesRef.current!.priceToCoordinate(currentPoint.price)

        if (x1 !== null && x2 !== null && y1 !== null && y2 !== null) {
          ctx.fillStyle = 'rgba(59, 130, 246, 0.2)'
          ctx.fillRect(x1, y1, x2 - x1, y2 - y1)
          ctx.strokeStyle = 'rgba(59, 130, 246, 0.8)'
          ctx.lineWidth = 2
          ctx.strokeRect(x1, y1, x2 - x1, y2 - y1)
        }
      }
    }
  }, [rectangles, horizontalLines, isDrawing, startPoint, currentPoint, drawingMode])

  // Keep ref updated with latest redrawCanvas to avoid stale closures in resize handler
  useEffect(() => {
    redrawCanvasRef.current = redrawCanvas
  }, [redrawCanvas])

  const handleChartClick = (event: React.MouseEvent<HTMLDivElement>) => {
    // Guard against interaction when unmounted or not interactive
    if (!isMountedRef.current || !interactive || drawingMode === 'none' || !chartRef.current || !seriesRef.current) return

    const rect = chartContainerRef.current!.getBoundingClientRect()
    const x = event.clientX - rect.left
    const y = event.clientY - rect.top

    const time = chartRef.current.timeScale().coordinateToTime(x)
    const price = seriesRef.current.coordinateToPrice(y)

    if (time === null || price === null) return

    const timeNum = toTimestamp(time)
    const priceNum = Number(price)

    if (timeNum === null) return

    if (drawingMode === 'horizontal-line') {
      const newLine: HorizontalLine = {
        id: Date.now().toString(),
        price: priceNum,
        color: '#f59e0b',
        label: `Liquidity ${priceNum.toFixed(2)}`
      }
      setHorizontalLines(prev => [...prev, newLine])
      setDrawingMode('none')
    } else if (drawingMode === 'rectangle') {
      if (!isDrawing) {
        setStartPoint({ time: timeNum, price: priceNum })
        setIsDrawing(true)
      } else {
        if (startPoint) {
          const newRect: Rectangle = {
            id: Date.now().toString(),
            time1: Math.min(startPoint.time, timeNum),
            time2: Math.max(startPoint.time, timeNum),
            price1: Math.min(startPoint.price, priceNum),
            price2: Math.max(startPoint.price, priceNum),
            color: 'rgba(59, 130, 246, 0.2)'
          }
          setRectangles(prev => [...prev, newRect])
          setIsDrawing(false)
          setStartPoint(null)
          setCurrentPoint(null)
          setDrawingMode('none')
        }
      }
    }
  }

  const handleChartMove = (event: React.MouseEvent<HTMLDivElement>) => {
    // Guard against interaction when unmounted or not interactive
    if (!isMountedRef.current || !interactive || !isDrawing || !startPoint || !chartRef.current || !seriesRef.current) return

    const rect = chartContainerRef.current!.getBoundingClientRect()
    const x = event.clientX - rect.left
    const y = event.clientY - rect.top

    const time = chartRef.current.timeScale().coordinateToTime(x)
    const price = seriesRef.current.coordinateToPrice(y)

    if (time === null || price === null) return

    const timeNum = toTimestamp(time)
    const priceNum = Number(price)

    if (timeNum === null) return

    setCurrentPoint({ time: timeNum, price: priceNum })
  }

  const clearDrawings = () => {
    setRectangles([])
    setHorizontalLines([])
    setIsDrawing(false)
    setStartPoint(null)
    setCurrentPoint(null)
    setDrawingMode('none')
  }

  const toggleReplayMode = () => {
    setIsReplayMode(!isReplayMode)
    setCurrentCandle(0)
    setIsPlaying(false)
  }

  const stepForward = () => {
    if (currentCandle < dataLength - 1) {
      setCurrentCandle(prev => prev + 1)
    }
  }

  const stepBackward = () => {
    if (currentCandle > 0) {
      setCurrentCandle(prev => prev - 1)
    }
  }

  const togglePlayPause = () => {
    setIsPlaying(!isPlaying)
  }

  const resetReplay = () => {
    setCurrentCandle(0)
    setIsPlaying(false)
  }

  return (
    <div className="w-full">
      {/* Replay Controls */}
      {interactive && isReplayMode && (
        <div className="mb-4 p-4 bg-gray-800 rounded-lg border border-gray-700">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-white font-semibold">Replay Mode</h3>
            <button
              onClick={toggleReplayMode}
              className="px-3 py-1 text-sm bg-gray-700 text-gray-300 rounded hover:bg-gray-600"
            >
              Exit Replay
            </button>
          </div>
          
          <div className="mb-3">
            <div className="flex items-center justify-between text-sm text-gray-400 mb-2">
              <span>Candle {currentCandle + 1} of {dataLength}</span>
              <span>{dataLength <= 1 ? 100 : Math.round(((currentCandle + 1) / dataLength) * 100)}%</span>
            </div>
            <div className="w-full bg-gray-700 rounded-full h-2">
              <div
                className="bg-blue-600 h-2 rounded-full transition-all"
                style={{ width: `${dataLength <= 1 ? 100 : ((currentCandle + 1) / dataLength) * 100}%` }}
              />
            </div>
          </div>

          <div className="flex gap-2 flex-wrap">
            <button
              onClick={resetReplay}
              className="px-4 py-2 bg-gray-700 text-white rounded hover:bg-gray-600"
              title="Reset to start"
            >
              Reset
            </button>
            <button
              onClick={stepBackward}
              disabled={currentCandle === 0}
              className="px-4 py-2 bg-gray-700 text-white rounded hover:bg-gray-600 disabled:opacity-50 disabled:cursor-not-allowed"
              title="Step back"
            >
              Step Back
            </button>
            <button
              onClick={togglePlayPause}
              className={`px-6 py-2 rounded font-semibold ${
                isPlaying
                  ? 'bg-amber-600 text-white hover:bg-amber-700'
                  : 'bg-green-600 text-white hover:bg-green-700'
              }`}
            >
              {isPlaying ? 'Pause' : 'Play'}
            </button>
            <button
              onClick={stepForward}
              disabled={currentCandle >= dataLength - 1}
              className="px-4 py-2 bg-gray-700 text-white rounded hover:bg-gray-600 disabled:opacity-50 disabled:cursor-not-allowed"
              title="Step forward"
            >
              Step Forward
            </button>
            
            <div className="flex gap-1">
              <button
                onClick={() => setPlaySpeed(1)}
                className={`px-3 py-2 rounded ${
                  playSpeed === 1
                    ? 'bg-blue-600 text-white'
                    : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                }`}
              >
                1x
              </button>
              <button
                onClick={() => setPlaySpeed(2)}
                className={`px-3 py-2 rounded ${
                  playSpeed === 2
                    ? 'bg-blue-600 text-white'
                    : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                }`}
              >
                2x
              </button>
              <button
                onClick={() => setPlaySpeed(4)}
                className={`px-3 py-2 rounded ${
                  playSpeed === 4
                    ? 'bg-blue-600 text-white'
                    : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                }`}
              >
                4x
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Drawing Tools */}
      {interactive && (
        <div className="mb-4 flex gap-2 flex-wrap">
          {!isReplayMode && (
            <>
              <button
                onClick={() => setDrawingMode(drawingMode === 'rectangle' ? 'none' : 'rectangle')}
                className={`px-4 py-2 rounded ${
                  drawingMode === 'rectangle'
                    ? 'bg-blue-600 text-white'
                    : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                }`}
              >
                Rectangle (OB/FVG)
              </button>
              <button
                onClick={() => setDrawingMode(drawingMode === 'horizontal-line' ? 'none' : 'horizontal-line')}
                className={`px-4 py-2 rounded ${
                  drawingMode === 'horizontal-line'
                    ? 'bg-amber-600 text-white'
                    : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                }`}
              >
                Horizontal Line (Liquidity)
              </button>
              <button
                onClick={clearDrawings}
                className="px-4 py-2 rounded bg-red-600 text-white hover:bg-red-700"
              >
                Clear All
              </button>
              {drawingMode !== 'none' && (
                <div className="px-4 py-2 bg-blue-900 text-blue-200 rounded">
                  {drawingMode === 'rectangle' && (isDrawing ? 'Click to finish rectangle' : 'Click to start rectangle')}
                  {drawingMode === 'horizontal-line' && 'Click to place horizontal line'}
                </div>
              )}
            </>
          )}
          <button
            onClick={toggleReplayMode}
          className={`px-4 py-2 rounded font-semibold ${
            isReplayMode
              ? 'bg-[color:var(--accent)] text-white hover:bg-[color:var(--accent-strong)]'
              : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
          }`}
          >
            {isReplayMode ? 'Exit' : 'Enter'} Replay Mode
          </button>
        </div>
      )}
      <div 
        className="w-full border border-gray-700 rounded-lg overflow-hidden"
        onClick={interactive ? handleChartClick : undefined}
        onMouseMove={interactive ? handleChartMove : undefined}
        style={{ cursor: interactive && drawingMode !== 'none' ? 'crosshair' : 'default' }}
      >
        <div ref={chartContainerRef} />
      </div>
    </div>
  )
}
