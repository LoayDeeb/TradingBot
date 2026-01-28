import { DefaultSession } from 'next-auth';

declare module 'next-auth' {
  /**
   * Extends the default session to include the user ID
   */
  interface Session {
    user: {
      id: string;
    } & DefaultSession['user'];
  }

  interface User {
    id: string;
  }
}

declare module 'next-auth/jwt' {
  interface JWT {
    id?: string;
  }
}
