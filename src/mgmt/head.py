from src.db import DB
from src.mgmt import ContentPlan, Advisor
from src.utils.avatar import Avatar
from src.utils.time import NextWeek


def create_content_plan(db: DB, avatar: Avatar, next_week: NextWeek) -> (ContentPlan, str):
    print(f"Generating content plan for "
          f"{avatar.first_name.capitalize()} {avatar.last_name.capitalize()} ({avatar.disc})...")

    advisor = Advisor(db, avatar.ident())

    current_chat_state = advisor.ask_roughly_week_plan(next_week)
    current_chat_state = advisor.ask_specific_content_ideas(current_chat_state)

    current_chat_state, instagram_feed_posts = advisor.get_instagram_feed_posts(current_chat_state)
    current_chat_state, instagram_reel_posts = advisor.get_instagram_reel_posts(current_chat_state)
    current_chat_state, instagram_story_posts = advisor.get_instagram_story_posts(current_chat_state)

    # print("\nFEED POSTS")
    # for i, post in enumerate(feed_posts):
    #     print(f"{i}: {post.release_time}")
    #     for image in post.images:
    #         print(image.prompt)
    #
    # print("\nREEL POSTS")
    # for i, post in enumerate(reel_posts):
    #     print(f"{i}: {post.release_time}")
    #     print(post.video.prompt)
    #
    # print("\nSTORY POSTS")
    # for weekday, posts in story_posts.items():
    #     print(weekday)
    #     for i, post in enumerate(posts):
    #         print(f"{i}: {post.release_time}")
    #         print(post.content)

    content_plan = ContentPlan(avatar=avatar,
                               cons_id=next_week.ident,
                               start_date=next_week.monday,
                               end_date=next_week.sunday,
                               instagram_feed_posts=instagram_feed_posts,
                               instagram_reel_posts=instagram_reel_posts,
                               instagram_story_posts=instagram_story_posts)

    lp_chat_history = DB.lp(avatar.cp_chat_history(content_plan.cons_id))
    current_chat_state.save(lp_chat_history)
    print("Chat history saved")

    lp_content_plan = DB.lp(avatar.cp_content_plan(content_plan.cons_id))
    content_plan.save(lp_content_plan)
    print("Content plan saved")

    # Upload Chat History
    if not db.upload_item(lp_chat_history, remove_lp=True):
        print(f"Failed to upload chat history: {lp_chat_history}")

    # Upload Content Plan
    if not db.upload_item(lp_content_plan, remove_lp=True):
        print(f"Failed to upload content plan: {lp_content_plan}")

    return content_plan, lp_content_plan
