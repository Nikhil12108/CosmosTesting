import streamlit as st
import os
import uuid
import datetime
from azure.cosmos import CosmosClient, PartitionKey, exceptions

# --- 1. Database Connection (Cached for Performance) ---

@st.cache_resource
def get_cosmos_container():
    """
    Connects to Cosmos DB and returns the container object.
    Uses Streamlit secrets.
    """
    try:
        ENDPOINT = st.secrets["cosmos"]["ENDPOINT"]
        KEY = st.secrets["cosmos"]["KEY"]
        DATABASE_NAME = st.secrets["cosmos"]["DATABASE_NAME"]
        CONTAINER_NAME = st.secrets["cosmos"]["CONTAINER_NAME"]

        client = CosmosClient(ENDPOINT, KEY)
        database = client.create_database_if_not_exists(id=DATABASE_NAME)
        container = database.create_container_if_not_exists(
            id=CONTAINER_NAME, 
            partition_key=PartitionKey(path="/userId")
        )
        print(f"Successfully connected to container '{CONTAINER_NAME}'.")
        return container
    
    except KeyError:
        st.error("Cosmos DB secrets not found. Please check your .streamlit/secrets.toml file.")
        return None
    except exceptions.CosmosHttpResponseError as e:
        st.error(f"Cosmos DB connection error: {e.message}")
        return None

# --- Main App Logic ---
st.title("User Feedback Portal 📝")

# Initialize connection
container = get_cosmos_container()

# Initialize session state to track which item we're editing
if 'item_to_edit' not in st.session_state:
    st.session_state['item_to_edit'] = None

if container:
    # --- 2. Create Tabs ---
    tab1, tab2 = st.tabs(["Submit New Review", "View All Reviews"])

    # --- TAB 1: SUBMIT NEW REVIEW ---
    # (This tab's logic is unchanged)
    with tab1:
        st.header("Submit Your Feedback")
        
        with st.form(key="feedback_form", clear_on_submit=True):
            col1, col2 = st.columns(2)
            with col1:
                user_id = st.text_input("Your User ID", "user-nikhil")
                page = st.text_input("Page URL", "/dashboard")
            with col2:
                rating = st.slider("Rating (1-5)", 1, 5, 3)
            
            comment = st.text_area("Your Feedback")
            tags = st.multiselect(
                "Tags", 
                ["ux-feedback", "bug-report", "feature-request", "support-request"]
            )
            submitted = st.form_submit_button("Submit Review")

        if submitted:
            if not comment or not user_id or not tags:
                st.warning("Please fill out all required fields (User ID, Feedback, Tags).")
            else:
                new_review = {
                    "id": str(uuid.uuid4()),
                    "userId": user_id,
                    "formType": "streamlit-feedback",
                    "timestamp": datetime.datetime.utcnow().isoformat() + "Z",
                    "status": "pending-review",
                    "tags": tags,
                    "formData": {
                        "page": page,
                        "rating": rating,
                        "comment": comment
                    }
                }
                
                try:
                    container.create_item(body=new_review)
                    st.success(f"Review submitted successfully! (ID: {new_review['id']})")
                except exceptions.CosmosHttpResponseError as e:
                    st.error(f"Error submitting review: {e.message}")

    # --- TAB 2: VIEW, UPDATE, and DELETE REVIEWS ---
    with tab2:
        st.header("All Submitted Reviews")

        # --- A. LOGIC FOR EDITING A REVIEW ---
        if st.session_state['item_to_edit']:
            item = st.session_state['item_to_edit']
            st.subheader(f"Editing Review ID: `{item['id']}`")

            # Create an edit form
            with st.form(key="edit_form"):
                # Get existing values
                current_comment = item['formData']['comment']
                current_rating = item['formData']['rating']
                current_status = item['status']
                
                # Get index for selectbox
                status_options = ["pending-review", "reviewed", "archived"]
                try:
                    current_status_index = status_options.index(current_status)
                except ValueError:
                    current_status_index = 0 # Default to first option if status is unknown

                # Display the form fields
                edit_comment = st.text_area("Feedback", current_comment)
                edit_rating = st.slider("Rating (1-5)", 1, 5, current_rating)
                edit_status = st.selectbox("Status", status_options, index=current_status_index)
                
                # Edit form buttons
                col1, col2 = st.columns(2)
                with col1:
                    save_button = st.form_submit_button("Save Changes", use_container_width=True)
                with col2:
                    cancel_button = st.form_submit_button("Cancel", use_container_width=True)

            if save_button:
                # Update the 'item' dictionary in memory
                item['formData']['comment'] = edit_comment
                item['formData']['rating'] = edit_rating
                item['status'] = edit_status
                
                try:
                    # --- 5. UPDATE (Upsert) Item ---
                    container.upsert_item(body=item)
                    st.success("Review updated successfully!")
                    st.session_state['item_to_edit'] = None # Exit edit mode
                    st.rerun() # Refresh the page
                except exceptions.CosmosHttpResponseError as e:
                    st.error(f"Error updating item: {e.message}")
            
            if cancel_button:
                st.session_state['item_to_edit'] = None # Exit edit mode
                st.rerun() # Refresh the page

        # --- B. LOGIC FOR SHOWING ALL REVIEWS ---
        else:
            if st.button("Refresh Reviews"):
                st.rerun()

            try:
                query = "SELECT * FROM c ORDER BY c.timestamp DESC"
                items = list(container.query_items(
                    query=query,
                    enable_cross_partition_query=True
                ))
                
                if not items:
                    st.info("No reviews found in the database.")
                else:
                    st.write(f"Total reviews: **{len(items)}**")
                    
                    # Display each item with buttons
                    for item in items:
                        st.subheader(f"User: `{item['userId']}` (Rating: {item['formData']['rating']}/5)")
                        st.write(f"**Feedback:** {item['formData']['comment']}")
                        st.caption(f"**Status:** {item['status']} | **ID:** {item['id']}")

                        # --- 6. UPDATE and DELETE Buttons ---
                        col1, col2 = st.columns(2)
                        with col1:
                            # "Update" button
                            if st.button("Update ✏️", key=f"update_{item['id']}", use_container_width=True):
                                # Set this item as the one to edit and rerun
                                st.session_state['item_to_edit'] = item
                                st.rerun()
                        
                        with col2:
                            # "Delete" button
                            if st.button("Delete 🗑️", key=f"delete_{item['id']}", use_container_width=True):
                                try:
                                    # --- 7. DELETE Item ---
                                    # We MUST provide the partition key to delete
                                    container.delete_item(item=item['id'], partition_key=item['userId'])
                                    st.success(f"Deleted review {item['id']}")
                                    st.rerun() # Refresh the list
                                except exceptions.CosmosHttpResponseError as e:
                                    st.error(f"Error deleting item: {e.message}")

                        with st.expander("View Full JSON"):
                            st.json(item)
                        st.divider()
                        
            except exceptions.CosmosHttpResponseError as e:
                st.error(f"Error fetching reviews: {e.message}")