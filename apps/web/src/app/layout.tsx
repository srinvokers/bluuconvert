import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'BluuConvert — Convert files fast, free, and private',
  description: 'Open-source file converter: images, documents and spreadsheets.',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="id" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: `(function(){try{var t=localStorage.getItem('oc-theme');if(t==='dark'||(!t&&matchMedia('(prefers-color-scheme: dark)').matches)){document.documentElement.classList.add('dark')}}catch(e){}})()` }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
