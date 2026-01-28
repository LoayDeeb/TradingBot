import type { NextAuthConfig } from 'next-auth';

export const authConfig = {
  pages: {
    signIn: '/login',
  },
  callbacks: {
    authorized({ auth, request: { nextUrl } }) {
      const isLoggedIn = !!auth?.user;
      const isOnDashboard = nextUrl.pathname.startsWith('/lessons');
      const isOnPractice = nextUrl.pathname.startsWith('/practice');
      const isOnWalkthroughs = nextUrl.pathname.startsWith('/walkthroughs');
      
      if (isOnDashboard || isOnPractice || isOnWalkthroughs) {
        if (isLoggedIn) return true;
        return false; // Redirect unauthenticated users to login page
      } else if (isLoggedIn) {
        return true;
      }
      return true;
    },
  },
  providers: [], // Add providers with an empty array for now
} satisfies NextAuthConfig;
