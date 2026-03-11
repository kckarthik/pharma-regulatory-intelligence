import React from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import {
  LayoutDashboard,
  Bell,
  BarChart3,
  FileText,
  MessageSquare,
  Pill,
} from 'lucide-react'

const navItems = [
  { to: '/', icon: LayoutDashboard, label: 'Dashboard', exact: true },
  { to: '/alerts', icon: Bell, label: 'Alerts' },
  { to: '/landscape', icon: BarChart3, label: 'Landscape' },
  { to: '/brief', icon: FileText, label: 'Weekly Brief' },
  { to: '/qa', icon: MessageSquare, label: 'Q&A' },
]

const pageTitles: Record<string, string> = {
  '/': 'Dashboard',
  '/alerts': 'Alert Feed',
  '/landscape': 'Competitive Landscape',
  '/brief': 'Weekly Brief',
  '/qa': 'Regulatory Q&A',
}

export default function Layout() {
  const location = useLocation()
  const pageTitle = pageTitles[location.pathname] ?? 'Pharma Intel'

  const today = new Date().toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  })

  return (
    <div className="flex h-screen overflow-hidden bg-navy-950">
      {/* Sidebar */}
      <aside className="w-60 flex-shrink-0 flex flex-col bg-navy-900 border-r border-navy-700">
        {/* Logo */}
        <div className="flex items-center gap-3 px-5 py-5 border-b border-navy-700">
          <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-blue-600">
            <Pill className="w-4 h-4 text-white" />
          </div>
          <span className="text-blue-400 font-semibold text-base tracking-tight">
            Pharma Intel
          </span>
        </div>

        {/* Navigation */}
        <nav className="flex-1 px-3 py-4 space-y-1">
          {navItems.map(({ to, icon: Icon, label, exact }) => (
            <NavLink
              key={to}
              to={to}
              end={exact}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-navy-800 text-blue-400 border-l-2 border-blue-500 pl-[10px]'
                    : 'text-slate-400 hover:text-slate-200 hover:bg-navy-800'
                }`
              }
            >
              <Icon className="w-4 h-4 flex-shrink-0" />
              {label}
            </NavLink>
          ))}
        </nav>

        {/* Footer */}
        <div className="px-5 py-4 border-t border-navy-700">
          <p className="text-xs text-slate-600 leading-relaxed">
            Data: ClinicalTrials.gov | openFDA | PubMed
          </p>
        </div>
      </aside>

      {/* Main content */}
      <div className="flex-1 flex flex-col overflow-hidden">
        {/* Top header */}
        <header className="flex items-center justify-between px-6 py-4 border-b border-navy-700 bg-navy-900 flex-shrink-0">
          <h1 className="text-lg font-semibold text-slate-100">{pageTitle}</h1>
          <span className="text-xs text-slate-500">Last updated: {today}</span>
        </header>

        {/* Page content */}
        <main className="flex-1 overflow-auto bg-navy-950 p-6">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
