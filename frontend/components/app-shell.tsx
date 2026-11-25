"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

type IconName = "search" | "grid" | "chart" | "arrow" | "spark";

function Icon({ name, size = 19 }: { name: IconName; size?: number }) {
  const paths: Record<IconName, ReactNode> = {
    search: <><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4 4" /></>,
    grid: <><rect x="3.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="3.5" y="13.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="13.5" width="7" height="7" rx="1.5" /></>,
    chart: <><path d="M4 19V5" /><path d="M4 19h16" /><path d="m7 15 3-4 3 2 5-7" /></>,
    arrow: <><path d="M7 17 17 7" /><path d="M8 7h9v9" /></>,
    spark: <><path d="m12 3 1.6 6.4L20 11l-6.4 1.6L12 19l-1.6-6.4L4 11l6.4-1.6L12 3Z" /><path d="m19 15 .7 2.3L22 18l-2.3.7L19 21l-.7-2.3L16 18l2.3-.7L19 15Z" /></>,
  };

  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {paths[name]}
    </svg>
  );
}

const navigation: { href: string; label: string; icon: IconName }[] = [
  { href: "/", label: "Поиск оборудования", icon: "search" },
  { href: "/catalog", label: "Каталог", icon: "grid" },
  { href: "/quality", label: "Качество поиска", icon: "chart" },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();

  return (
    <div className="app-frame">
      <aside className="sidebar">
        <Link className="brand" href="/" aria-label="TenderMatch AI — на главную">
          <span className="brand-mark"><Icon name="spark" size={21} /></span>
          <span className="brand-copy"><strong>TenderMatch</strong><small>AI · подбор оборудования</small></span>
        </Link>

        <div className="sidebar-section-label">Рабочее пространство</div>
        <nav className="main-nav" aria-label="Основная навигация">
          {navigation.map((item) => {
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link className={`nav-link${active ? " active" : ""}`} href={item.href} key={item.href} aria-current={active ? "page" : undefined}>
                <Icon name={item.icon} />
                <span>{item.label}</span>
                {active && <span className="nav-active-dot" />}
              </Link>
            );
          })}
        </nav>

        <div className="sidebar-spacer" />
        <div className="sidebar-footnote">
          <span className="footnote-icon"><Icon name="spark" size={17} /></span>
          <div><strong>Технический подбор</strong><p>Решение опирается на параметры каталога и не заменяет инженерную проверку.</p></div>
        </div>
        <div className="sidebar-version">FastAPI <span className="version-separator">·</span> этап 3</div>
      </aside>

      <div className="content-frame">
        <header className="topbar">
          <div className="mobile-brand">
            <span className="brand-mark"><Icon name="spark" size={18} /></span>
            <strong>TenderMatch</strong>
          </div>
          <div className="breadcrumb"><span>Рабочее пространство</span><span className="breadcrumb-slash">/</span><strong>{navigation.find((item) => item.href === pathname)?.label ?? "TenderMatch AI"}</strong></div>
          <div className="topbar-right"><span className="api-tag">FastAPI</span><span className="avatar" aria-label="Профиль пользователя">TM</span></div>
        </header>
        <main className="main-content">{children}</main>
        <nav className="mobile-nav" aria-label="Основная навигация">
          {navigation.map((item) => {
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return <Link className={active ? "mobile-nav-link active" : "mobile-nav-link"} href={item.href} key={item.href} aria-current={active ? "page" : undefined}><Icon name={item.icon} size={20} /><span>{item.label}</span></Link>;
          })}
        </nav>
      </div>
    </div>
  );
}
