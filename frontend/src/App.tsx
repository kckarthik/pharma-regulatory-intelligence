import React from 'react'
import { Routes, Route, Navigate } from 'react-router-dom'
import Layout from './components/Layout'
import Dashboard from './pages/Dashboard'
import AlertFeed from './pages/AlertFeed'
import Landscape from './pages/Landscape'
import WeeklyBrief from './pages/WeeklyBrief'
import QA from './pages/QA'

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/alerts" element={<AlertFeed />} />
        <Route path="/landscape" element={<Landscape />} />
        <Route path="/brief" element={<WeeklyBrief />} />
        <Route path="/qa" element={<QA />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
