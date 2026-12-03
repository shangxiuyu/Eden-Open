import asyncio
import sys
import os

# Add parent directory to path to import ahub
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ahub import Hub, EchoAgent, TerminalAgent, Room

async def main():
    hub = Hub()
    
    # Create a room
    room = hub.create_room("dev-talk")
    
    # Create an Echo Agent
    echo_bot = EchoAgent("EchoBot")
    hub.register(echo_bot)
    room.add_agent(echo_bot)
    
    # Create a simple Terminal Agent (using 'echo' command or python)
    # Let's use a python script that just prints "Hello from subprocess" after a delay
    # Or simpler: just use 'echo "Hello World"' but that exits immediately.
    # Let's use 'cat' so it acts as an echo server? No, 'cat' waits for input.
    # If we use TerminalAgent wrapper on 'cat', when we send message to it, it writes to stdin, cat writes to stdout, which we read and send back.
    # So it's effectively another Echo Agent but running as a subprocess!
    cat_agent = TerminalAgent("CatBot", "cat")
    hub.register(cat_agent)
    room.add_agent(cat_agent)
    
    # Start the cat subprocess
    await cat_agent.start()
    
    # Simulate a user sending a message to the room
    # Check if we can just broadcast a message as a "User"
    from ahub import Message
    
    user_msg = Message(
        sender_id="User1",
        content="Hello Ahub!",
    )
    
    print("--- Starting Chat ---")
    await room.broadcast(user_msg)
    
    # Give some time for agents to respond
    await asyncio.sleep(2)
    
    print("--- Sending another message ---")
    user_msg2 = Message(
        sender_id="User1",
        content="Are you there?",
    )
    await room.broadcast(user_msg2)
    
    await asyncio.sleep(2)
    print("--- End ---")

if __name__ == "__main__":
    asyncio.run(main())
