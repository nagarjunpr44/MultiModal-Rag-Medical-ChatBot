import { ChatPage } from '@/features/chat/components/chat-page';

function App() {
  return (
    <main className="min-h-screen w-full bg-black text-white">
      <section className="flex justify-center items-start w-full">
        <ChatPage />
      </section>
    </main>
  );
}

export default App;
