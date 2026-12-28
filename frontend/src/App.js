import React, { Suspense, lazy } from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { Toaster } from "sonner";
import "@/App.css";
import { AuthProvider, useAuth } from "@/lib/auth";
import { ThemeProvider } from "@/lib/theme";
import Layout from "@/components/Layout";
import Dashboard from "@/pages/Dashboard";
import WebinarDetail from "@/pages/WebinarDetail";
import ApprovalQueue from "@/pages/ApprovalQueue";
import Analytics from "@/pages/Analytics";
import Schedule from "@/pages/Schedule";
import Settings from "@/pages/Settings";
import BrandKit from "@/pages/BrandKit";
import Integrations from "@/pages/Integrations";
import Billing from "@/pages/Billing";
import Checkout from "@/pages/Checkout";
import GrowthReview from "@/pages/GrowthReview";
import LinkBuilding from "@/pages/LinkBuilding";
import ContentLibrary from "@/pages/ContentLibrary";
import AdminDashboard from "@/pages/AdminDashboard";
import Waitlist from "@/pages/Waitlist";
import EmailAnalytics from "@/pages/EmailAnalytics";
import PublicRegister from "@/pages/PublicRegister";
import ClientConnect from "@/pages/ClientConnect";
import Landing from "@/pages/Landing";
import Login from "@/pages/Login";
import ForgotPassword from "@/pages/ForgotPassword";
import ResetPassword from "@/pages/ResetPassword";
import NotFound from "@/pages/NotFound";
import Contacts from "@/pages/Contacts";
import Register from "@/pages/Register";
import Blog from "@/pages/Blog";
import { UseCaseIndex, UseCasePage, PlatformIndex, PlatformPage } from "@/pages/Landings";
import Compare, { CompareIndex, ToolPage, ToolsIndex, Guide, EmbedTool, BestList } from "@/pages/Compare";
import About from "@/pages/About";
import Privacy from "@/pages/Privacy";
import Terms from "@/pages/Terms";
import Support from "@/pages/Support";
import BlogPost from "@/pages/BlogPost";

function Protected({ children }) {
  const { user, loading } = useAuth();
  if (loading) return (
    <div className="min-h-screen bg-[#fffaf5] flex items-center justify-center">
      <div className="w-7 h-7 border-2 border-orange-500 border-t-transparent rounded-full animate-spin" />
    </div>
  );
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`} replace />;
  return children;
}

export default function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <BrowserRouter>
          <Toaster position="top-right" richColors />
          <Suspense fallback={<div style={{display:"flex",alignItems:"center",justifyContent:"center",minHeight:"100vh"}}><div style={{width:32,height:32,border:"2px solid #EA580C",borderTopColor:"transparent",borderRadius:"50%",animation:"spin 0.8s linear infinite"}}/></div>}>
            <Routes>
              {/* Public marketing pages */}
              <Route path="/" element={<Landing />} />
              <Route path="/login" element={<Login />} />
              <Route path="/forgot-password" element={<ForgotPassword />} />
              <Route path="/reset-password" element={<ResetPassword />} />
              <Route path="/register" element={<Register />} />
            <Route path="/waitlist" element={<Waitlist />} />
              <Route path="/r/:wid" element={<PublicRegister />} />
              <Route path="/connect/:token" element={<ClientConnect />} />
              <Route path="/checkout" element={<Checkout />} />
              <Route path="/checkout/:plan" element={<Checkout />} />
              <Route path="/about" element={<About />} />
              <Route path="/privacy" element={<Privacy />} />
              <Route path="/terms" element={<Terms />} />
              <Route path="/support" element={<Support />} />
              <Route path="/blog" element={<Blog />} />
              <Route path="/blog/:slug" element={<BlogPost />} />
              <Route path="/compare" element={<CompareIndex />} />
              <Route path="/compare/:competitor" element={<Compare />} />
              <Route path="/tools" element={<ToolsIndex />} />
              <Route path="/tools/:tool" element={<ToolPage />} />
              <Route path="/webinar-attendance" element={<Guide />} />
              <Route path="/use-cases" element={<UseCaseIndex />} />
              <Route path="/use-cases/:slug" element={<UseCasePage />} />
              <Route path="/integrations" element={<PlatformIndex />} />
              <Route path="/integrations/:slug" element={<PlatformPage />} />
              <Route path="/best-webinar-reminder-software" element={<BestList />} />
              <Route path="/embed/:tool" element={<EmbedTool />} />

              {/* Protected app */}
              <Route element={<Protected><Layout /></Protected>}>
                <Route path="/app" element={<Dashboard />} />
                <Route path="/app/webinars/:id" element={<WebinarDetail />} />
                <Route path="/app/approvals" element={<ApprovalQueue />} />
                <Route path="/app/analytics" element={<Analytics />} />
                <Route path="/app/schedule" element={<Schedule />} />
                <Route path="/app/settings" element={<Settings />} />
                <Route path="/app/brand" element={<BrandKit />} />
                <Route path="/app/integrations" element={<Integrations />} />
                <Route path="/app/billing" element={<Billing />} />
                <Route path="/app/growth" element={<GrowthReview />} />
                <Route path="/app/links" element={<LinkBuilding />} />
                <Route path="/app/library" element={<ContentLibrary />} />
                <Route path="/app/admin" element={<AdminDashboard />} />
                <Route path="/app/email" element={<EmailAnalytics />} />
                <Route path="/app/contacts" element={<Contacts />} />
              </Route>

              {/* Legacy redirects */}
              <Route path="/dashboard" element={<Navigate to="/app" replace />} />
              <Route path="*" element={<NotFound />} />
            </Routes>

        </Suspense>
        </BrowserRouter>
      </AuthProvider>
    </ThemeProvider>
  );
}

