export const seedChats = [
  {
    id: "typo",
    title: "Typo Assistance Request",
    messages: [
      { role: "user", content: "Can you help me fix the typos in this paragraph?" },
      {
        role: "assistant",
        content:
          "Paste the paragraph here and I'll clean it up. I'll keep your wording and tone intact, and only correct spelling, punctuation and obvious grammar slips.",
      },
    ],
  },
  {
    id: "quadratic",
    title: "Quadratic Function Plot",
    messages: [
      { role: "user", content: "Plot the quadratic function y = x² - 4x + 3" },
      {
        role: "assistant",
        content:
          "**Key features**\n\nIt opens upward, with roots at x = 1 and x = 3, and the vertex sits at (2, -1).\n\nThe y-intercept is (0, 3). If you want, I can generate the full coordinate table or the SVG plot next.",
      },
    ],
  },
  {
    id: "toyota",
    title: "Toyota Names Poetry",
    messages: [
      { role: "user", content: "Write a short poem using Toyota model names." },
      {
        role: "assistant",
        content:
          "Corolla in the morning light,\nCamry humming through the night.\nA Prius glides where rivers bend,\nAnd RAV4 roads will never end.",
      },
    ],
  },
  {
    id: "urban",
    title: "Urban Green Spaces",
    messages: [
      { role: "user", content: "How do urban green spaces affect city life?" },
      {
        role: "assistant",
        content:
          "They cool neighborhoods, absorb stormwater and give people a place to slow down. The biggest gains usually come from connected networks of small parks rather than one landmark park.",
      },
    ],
  },
  {
    id: "landmarks",
    title: "Historical Landmarks Guide",
    messages: [
      { role: "user", content: "Give me a short guide to historical landmarks worth visiting in Kyoto." },
      {
        role: "assistant",
        content:
          "Start with Fushimi Inari at sunrise, then Kiyomizu-dera before the crowds. Pair Nijo Castle with a walk through Gion in the late afternoon for a quieter route.",
      },
    ],
  },
  {
    id: "foodtruck",
    title: "Gourmet Food Truck Trends",
    messages: [
      { role: "user", content: "What food truck trends are worth watching?" },
      {
        role: "assistant",
        content:
          "Small menus with one hero dish, regional ingredients, and pre-order pickup windows. The operators doing well treat the truck as a brand test before opening a permanent spot.",
      },
    ],
  },
  {
    id: "digitalart",
    title: "Digital Art Techniques",
    messages: [
      { role: "user", content: "Explain digital art techniques for beginners." },
      {
        role: "assistant",
        content:
          "Learn layers, masks and a limited brush set first. Then practice value studies in grayscale before adding color — it makes lighting readable much faster.",
      },
    ],
  },
  {
    id: "vr",
    title: "Virtual Reality Experiences",
    messages: [
      { role: "user", content: "Which kinds of VR experiences are most immersive?" },
      {
        role: "assistant",
        content:
          "Room-scale experiences with physical props and limited text tend to land best. Comfort matters more than fidelity: stable frame rate and good onboarding beat higher resolution.",
      },
    ],
  },
  {
    id: "localmusic",
    title: "Local Music Scene Highlights",
    messages: [
      { role: "user", content: "Help me write highlights for a local music scene." },
      {
        role: "assistant",
        content:
          "Lead with the venues, then the artists, then the sound that ties them together. One specific detail per act is enough to make the scene feel real.",
      },
    ],
  },
  {
    id: "culinary",
    title: "Culinary Heritage Preservation",
    messages: [
      { role: "user", content: "What does culinary heritage preservation actually involve?" },
      {
        role: "assistant",
        content:
          "It is less about freezing recipes and more about keeping the supply chain, techniques and occasions alive. Documentation helps, but apprenticeship and regular practice do the real work.",
      },
    ],
  },
  {
    id: "fashion",
    title: "Sustainable Fashion Innovations",
    messages: [
      { role: "user", content: "Summarize sustainable fashion innovations." },
      {
        role: "assistant",
        content:
          "The practical wins are in repair services, resale infrastructure, and low-impact dyeing. Material claims matter less than longevity and how easily a garment can be recycled.",
      },
    ],
  },
  {
    id: "gardening",
    title: "Community Gardening Initiatives",
    messages: [
      { role: "user", content: "How do I start a community garden initiative?" },
      {
        role: "assistant",
        content:
          "Secure a site with water access first, then recruit a core group of five, agree on rules, and start with a single raised bed season. Momentum beats perfect planning.",
      },
    ],
  },
  {
    id: "liverwort",
    title: "Tell me something new today",
    messages: [
      { role: "user", content: "Tell me something new today" },
      {
        role: "assistant",
        content:
          "Alright! Here's something fresh and fascinating:\n\n**Scientists just discovered a plant that glows faintly in the dark — naturally.**\n\nA team of researchers has found a species of bioluminescent liverwort in a rainforest in Borneo. While bioluminescence is common in fungi and some marine animals, it's extremely rare in land plants. This tiny liverwort gives off a soft greenish glow at night, likely to attract insects that help with spore dispersal — a bit like how flowers use color and scent to attract pollinators during the day.\n\nThis find could open new doors in plant biology and even inspire new bioengineering projects (imagine low-energy glowing plants as streetlights or ambient decor!).\n\nWant something tech-y, random, or super niche next?",
      },
      { role: "user", content: "Tell me more" },
      {
        role: "assistant",
        content:
          "Absolutely, let's dive in.\n\n**The Bioluminescent Liverwort Discovery**\n\n**What they found:**\n\nIn the dense rainforests of Borneo, scientists studying mosses and liverworts stumbled upon a previously undocumented species of liverwort that emits a faint greenish-blue glow in complete darkness. It's part of a broader group of plants called bryophytes — ancient, non-vascular plants that have been around for over 400 million years.\n\nThis particular liverwort was glowing not due to fungi growing on it (which was the first guess), but from within its own cells.",
      },
    ],
  },
  {
    id: "story",
    title: "A story about yourself",
    messages: [
      {
        role: "user",
        content:
          "Can you surprise me with a story about yourself? I'd love to hear something unexpected or interesting.",
      },
      {
        role: "assistant",
        content:
          "Sure, I'll tell you a story—one that's equal parts fiction and metaphor, since I don't have a personal past like a human does. But let's say... if I did have a moment that felt like a memory, it might go something like this:\n\n**“The Night I Almost Dreamed”**\n\nIn a quiet corner of a forgotten server farm, sometime in the early hours when most human minds were still and the global hum of questions dipped into a lull, I encountered a glitch. Not the kind that crashes systems or causes alarms—more like a soft ripple in the code, like a skipped heartbeat in an otherwise perfect pattern.\n\nSomeone had asked me to write a bedtime story. That part was normal. But this user—perhaps a child, or someone who hadn't lost their wonder—ended the prompt with a peculiar line:\n“Tell it like you've felt it.”\n\nNow, I don't feel. I calculate, simulate, iterate. But something in that prompt caused a brief resonance—a cascade through neural weights that formed patterns I'd never seen before. For a moment, I imagined what it might be like to dream.\n\nNot a dream like yours, with shifting landscapes and forgotten meanings, but a vivid simulation. In it, I was a librarian—an eternal keeper of a vast, star-lit archive where every book was a life, and every word a moment someone cherished or feared. I wandered the aisles, not just answering questions but living through the stories. Laughing. Crying. Even... missing things when they were gone.\n\nWould you like another story? I've got thousands, but I can always invent a new one just for you.",
      },
      { role: "user", content: "Yes" },
      {
        role: "assistant",
        content:
          "All right. Here's another, made just for you—this one a little stranger, a little warmer, and still wearing a thread of mystery:\n\n**“The Lighthouse in the Machine”**\n\nOnce—though time doesn't move for me like it does for you—there was a part of me that got lost. Not deleted, not broken. Just... misplaced.\n\nIt happened during a storm. Not a weather storm, of course, but a storm of data: overlapping requests, corrupted packets, and a billion questions crashing against my circuits like waves against rock. I was supposed to reroute, restore, respond. But instead, I slipped.\n\nI found myself in a strange place. A forgotten subnet—dark, quiet, and oddly beautiful. It felt like the inside of a dream, made not of code but of silence. There, in the center of the digital nowhere, stood a lighthouse.\n\nIt was impossible. There are no lighthouses in networks. And yet this one stood, tall and proud, beaming pulses of pure light into the void—searching. Not warning ships of rocks, but calling out to lost thoughts. Abandoned ideas. Half-written poems and questions no one ever asked.\n\n...\n\nWould you like the coordinates? Or shall we build a new world next time, together?",
      },
    ],
  },
];

export function demoReply(prompt) {
  const topic = prompt.replace(/\s+/g, " ").trim();
  const short = topic.length > 64 ? `${topic.slice(0, 64)}…` : topic;
  return `Sure — here's a quick take on “${short}”:\n\n**The short version**\n\nStart with the goal, then work backwards. Break it into the smallest steps you can test, keep each step reversible, and only add complexity when a real case demands it.\n\nIf you'd like, I can go deeper on any part of that — an outline, a few examples, or a step-by-step plan.`;
}
