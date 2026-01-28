"use client";
import Link from "next/link";
import { useState, useEffect } from "react";
import { usePathname } from "next/navigation";
export default function Header() {
  const [menuOpen, setMenuOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const pathname = usePathname();
  const navLinks = [
    { href: "/", label: "Home", icon: "H" },
    { href: "/lessons", label: "Lessons", icon: "L" },
    { href: "/practice", label: "Practice", icon: "P" },
    { href: "/walkthroughs", label: "Walkthroughs", icon: "W" },
  ];
  useEffect(() => {
    const handleScroll = () => {
      setScrolled(window.scrollY > 20);
    };
    window.addEventListener("scroll", handleScroll);
    return () => window.removeEventListener("scroll", handleScroll);
  }, []);
  // Close mobile menu when route changes
  useEffect(() => {
    setMenuOpen(false);
  }, [pathname]);
  // Prevent body scroll when mobile menu is open
  useEffect(() => {
    if (menuOpen) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "unset";
    }
    return () => {
      document.body.style.overflow = "unset";
    };
  }, [menuOpen]);
  return (
    <>
      <header
        className={`fixed top-0 left-0 right-0 z-50 transition-all duration-500 ${
          scrolled
            ? "glass-card-elevated shadow-2xl"
            : "bg-transparent border-b border-[color:var(--border-subtle)]"
        }`}
        style={{
          backdropFilter: scrolled ? "blur(16px)" : "blur(8px)",
          WebkitBackdropFilter: scrolled ? "blur(16px)" : "blur(8px)",
        }}
      >
        <nav className="mx-auto flex max-w-7xl items-center justify-between px-4 sm:px-6 lg:px-8 py-4">
          {/* Logo */}
          <Link href="/" className="flex items-center gap-3 group">
            <div className="relative">
              <div className="absolute inset-0 bg-gradient-to-br from-[color:var(--primary)] to-[color:var(--accent)] rounded-2xl blur-md opacity-50 group-hover:opacity-75 transition-opacity duration-300" />
              <div className="relative flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-[color:var(--primary)] to-[color:var(--accent)] shadow-lg">
                <span className="font-display text-lg font-bold text-white">S</span>
              </div>
            </div>
            <div className="hidden sm:block">
              <div className="font-display text-xl font-semibold text-[color:var(--foreground)] group-hover:text-[color:var(--primary-light)] transition-colors">
                SMC Academy
              </div>
              <div className="text-xs font-mono uppercase tracking-[0.2em] text-[color:var(--foreground-subtle)]">
                Smart Money Concepts
              </div>
            </div>
          </Link>
          {/* Desktop Navigation */}
          <div className="hidden md:flex items-center gap-8">
            <ul className="flex items-center gap-1">
              {navLinks.map((link) => {
                const isActive = pathname === link.href;
                return (
                  <li key={link.href}>
                    <Link
                      href={link.href}
                      className={`relative px-4 py-2 text-sm font-semibold transition-all duration-300 rounded-xl group ${
                        isActive ? "text-[color:var(--primary-light)]"
                          : "text-[color:var(--foreground-muted)] hover:text-[color:var(--foreground)]"
                      }`}
                    >
                      <span className="relative z-10 flex items-center gap-2">
                        <span className="text-xs opacity-60">{link.icon}</span>
                        {link.label}
                      </span>
                      {isActive && (
                        <span className="absolute inset-0 bg-gradient-to-r from-[color:var(--primary-glow)] to-[color:var(--accent-glow)] rounded-xl opacity-20" />
                      )}
                      <span className="absolute inset-0 bg-[color:var(--surface-hover)] rounded-xl opacity-0 group-hover:opacity-100 transition-opacity duration-300" />
                    </Link>
                  </li>
                );
              })}
            </ul>
            <Link
              href="/lessons"
              className="btn-primary inline-flex items-center gap-2"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 7l5 5m0 0l-5 5m5-5H6" />
              </svg>
              Start Learning
            </Link>
          </div>
          {/* Mobile Menu Button */}
          <button
            onClick={() => setMenuOpen(!menuOpen)}
            className="md:hidden relative h-10 w-10 rounded-xl glass-card flex items-center justify-center transition-all duration-300 hover:scale-105"
            aria-expanded={menuOpen}
            aria-label="Toggle navigation menu"
          >
            <div className="flex flex-col items-center justify-center w-5 h-5 relative">
              <span
                className={`absolute w-5 h-0.5 bg-[color:var(--foreground)] rounded-full transition-all duration-300 ${
                  menuOpen ? "rotate-45" : "-translate-y-1.5"
                }`}
              />
              <span
                className={`absolute w-5 h-0.5 bg-[color:var(--foreground)] rounded-full transition-all duration-300 ${
                  menuOpen ? "opacity-0" : "opacity-100"
                }`}
              />
              <span
                className={`absolute w-5 h-0.5 bg-[color:var(--foreground)] rounded-full transition-all duration-300 ${
                  menuOpen ? "-rotate-45" : "translate-y-1.5"
                }`}
              />
            </div>
          </button>
        </nav>
      </header>
      {/* Mobile Menu Overlay */}
      <div
        className={`fixed inset-0 bg-black/60 backdrop-blur-sm z-40 md:hidden transition-opacity duration-300 ${
          menuOpen ? "opacity-100" : "opacity-0 pointer-events-none"
        }`}
        onClick={() => setMenuOpen(false)}
      />
      {/* Mobile Menu Drawer */}
      <div
        className={`fixed top-0 right-0 bottom-0 w-full max-w-sm z-50 md:hidden transition-transform duration-500 ease-out ${
          menuOpen ? "translate-x-0" : "translate-x-full"
        }`}
      >
        <div className="h-full glass-card-elevated border-l border-[color:var(--border-strong)] flex flex-col">
          {/* Mobile Menu Header */}
          <div className="flex items-center justify-between p-6 border-b border-[color:var(--border)]">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-[color:var(--primary)] to-[color:var(--accent)]">
                <span className="font-display text-base font-bold text-white">S</span>
              </div>
              <div>
                <div className="font-display text-lg font-semibold text-[color:var(--foreground)]">
                  SMC Academy
                </div>
                <div className="text-xs font-mono uppercase tracking-wider text-[color:var(--foreground-subtle)]">
                  Navigation
                </div>
              </div>
            </div>
            <button
              onClick={() => setMenuOpen(false)}
              className="h-10 w-10 rounded-xl glass-card-subtle flex items-center justify-center hover:bg-[color:var(--surface-hover)] transition-colors"
              aria-label="Close menu"
            >
              <svg className="w-5 h-5 text-[color:var(--foreground)]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>
          {/* Mobile Navigation Links */}
          <div className="flex-1 overflow-y-auto px-6 py-8">
            <nav className="space-y-2">
              {navLinks.map((link, index) => {
                const isActive = pathname === link.href;
                return (
                  <Link
                    key={link.href}
                    href={link.href}
                    className={`group block px-5 py-4 rounded-2xl font-semibold transition-all duration-300 ${
                      isActive ? "glass-card-elevated text-[color:var(--primary-light)] glow-primary"
                        : "glass-card-subtle text-[color:var(--foreground-muted)] hover:glass-card hover:text-[color:var(--foreground)]"
                    }`}
                    style={{
                      animationDelay: `${index * 0.05}s`,
                    }}
                  >
                    <div className="flex items-center gap-4">
                      <span className="text-2xl">{link.icon}</span>
                      <div className="flex-1">
                        <div className="text-base">{link.label}</div>
                        {isActive && (
                          <div className="text-xs text-[color:var(--foreground-subtle)] mt-0.5">
                            Current page
                          </div>
                        )}
                      </div>
                      <svg
                        className={`w-5 h-5 transition-transform duration-300 ${isActive ? 'translate-x-0' : '-translate-x-2 opacity-0 group-hover:translate-x-0 group-hover:opacity-100'}`}
                        fill="none"
                        viewBox="0 0 24 24"
                        stroke="currentColor"
                      >
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
                      </svg>
                    </div>
                  </Link>
                );
              })}
            </nav>
          </div>
          {/* Mobile Menu Footer */}
          <div className="p-6 border-t border-[color:var(--border)]">
            <Link
              href="/lessons"
              className="btn-primary w-full flex items-center justify-center gap-2 text-center"
            >
              <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 7l5 5m0 0l-5 5m5-5H6" />
              </svg>
              Start Learning
            </Link>
            <div className="mt-4 text-center text-xs text-[color:var(--foreground-subtle)]">
              (c) 2026 SMC Academy
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
